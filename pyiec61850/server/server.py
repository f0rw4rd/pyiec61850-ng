#!/usr/bin/env python3
"""
IEC 61850 Server

High-level wrapper for libiec61850 IedServer providing
IEC 61850 MMS server functionality with data model management,
control handlers, and GOOSE publishing.

Example:
    from pyiec61850.server import IedServer

    with IedServer("model.cfg") as server:
        server.start(102)
        server.update_boolean("myLD/GGIO1.Ind1.stVal", True)
        # ... serve clients ...
        server.stop()
"""

import logging
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional

try:
    import pyiec61850.pyiec61850 as iec61850

    _HAS_IEC61850 = True
except ImportError:
    _HAS_IEC61850 = False
    iec61850 = None

from .._libload import require_library
from .exceptions import (
    AlreadyRunningError,
    ControlHandlerError,
    LibraryNotFoundError,
    ModelError,
    NotRunningError,
    ServerError,
    UpdateError,
)
from .types import ConnectionEvent, ConnectionEventKind, ConnectionInfo, ServerConfig

logger = logging.getLogger(__name__)


def _ms_to_datetime(ms: int) -> datetime:
    return datetime.fromtimestamp(ms / 1000.0, tz=timezone.utc)


def _parse_connection_record(record: Optional[str]) -> Optional[ConnectionInfo]:
    """Parse a native "connId;connectedAtMs;peer;local" tracking record.

    Returns None for a NULL/malformed record (a stale index between the
    count and get calls is expected, not an error).
    """
    if not record:
        return None
    parts = record.split(";", 3)
    if len(parts) != 4:
        return None
    try:
        conn_id = int(parts[0])
        connected_at_ms = int(parts[1])
    except ValueError:
        return None
    return ConnectionInfo(
        conn_id=conn_id,
        peer_address=parts[2],
        local_address=parts[3],
        connected_at=_ms_to_datetime(connected_at_ms),
    )


def _parse_connection_event(record: Optional[str]) -> Optional[ConnectionEvent]:
    """Parse a native "connId;connected;timeMs;peer" event record."""
    if not record:
        return None
    parts = record.split(";", 3)
    if len(parts) != 4:
        return None
    try:
        conn_id = int(parts[0])
        connected = int(parts[1])
        time_ms = int(parts[2])
    except ValueError:
        return None
    kind = ConnectionEventKind.CONNECTED if connected else ConnectionEventKind.DISCONNECTED
    return ConnectionEvent(
        conn_id=conn_id,
        kind=kind,
        timestamp=_ms_to_datetime(time_ms),
        peer_address=parts[3],
    )


class IedServer:
    """
    High-level IEC 61850 MMS Server.

    Wraps libiec61850 IedServer with proper resource management
    and a Python-friendly interface for serving IEC 61850 data.

    Attributes:
        is_running: Whether the server is currently running
        port: Port the server is listening on

    Example:
        server = IedServer("model.cfg")
        server.start(102)
        server.update_float("myLD/MMXU1.TotW.mag.f", 1234.5)
        server.stop()
    """

    def __init__(self, model_path: Optional[str] = None, config: Optional[ServerConfig] = None):
        """
        Initialize IEC 61850 server.

        Args:
            model_path: Path to ICD/SCL model file, or None for runtime model
            config: Server configuration (uses defaults if None)

        Raises:
            LibraryNotFoundError: If pyiec61850 is not available
            ModelError: If model file cannot be loaded
        """
        require_library(LibraryNotFoundError)

        self._config = config or ServerConfig()
        self._model = None
        self._server = None
        self._ied_server_config = None
        self._running = False
        self._port = self._config.port

        # Control handler references (prevent GC)
        self._control_subscribers: Dict[str, Any] = {}
        self._control_handlers: Dict[str, Any] = {}

        # Connection tracking (enable_connection_tracking / get_connections)
        self._track_connections = False
        self._track_max_events = 256
        self._tracking_installed = False

        # Load model if path provided
        if model_path:
            self._load_model(model_path)

    @property
    def is_running(self) -> bool:
        """Check if server is running."""
        return self._running

    @property
    def port(self) -> int:
        """Return the configured port."""
        return self._port

    def _load_model(self, model_path: str) -> None:
        """Load the IEC 61850 data model from file."""
        try:
            # The plain ConfigFileParser_createModelFromConfigFile binding
            # expects a C FILE* (SWIG type "FileHandle"), not a Python
            # path. Prefer the ..._Ex variant that takes a filename;
            # it is the only form callable from Python with a str.
            if hasattr(iec61850, "ConfigFileParser_createModelFromConfigFileEx"):
                self._model = iec61850.ConfigFileParser_createModelFromConfigFileEx(model_path)
            elif hasattr(iec61850, "IedModel_createFromConfigFile"):
                self._model = iec61850.IedModel_createFromConfigFile(model_path)
            else:
                raise ModelError("No model loading API available in bindings")

            if not self._model:
                raise ModelError(f"Failed to load model from '{model_path}'")

            logger.info(f"Loaded IEC 61850 model from {model_path}")

        except ModelError:
            raise
        except Exception as e:
            raise ModelError(f"Failed to load model from '{model_path}': {e}")

    def start(self, port: int = 102) -> None:
        """
        Start the IEC 61850 server.

        Args:
            port: TCP port to listen on (default 102)

        Raises:
            AlreadyRunningError: If server is already running
            ServerError: If server fails to start
            ModelError: If no model is loaded
        """
        if self._running:
            raise AlreadyRunningError()

        if not self._model:
            raise ModelError("No data model loaded")

        try:
            self._port = port

            # Create server configuration
            if hasattr(iec61850, "IedServerConfig_create"):
                self._ied_server_config = iec61850.IedServerConfig_create()
                if self._ied_server_config:
                    if hasattr(iec61850, "IedServerConfig_setMaxMmsConnections"):
                        iec61850.IedServerConfig_setMaxMmsConnections(
                            self._ied_server_config, self._config.max_connections
                        )
                    if self._config.file_service_base_path and hasattr(
                        iec61850, "IedServerConfig_setFileServiceBasePath"
                    ):
                        iec61850.IedServerConfig_setFileServiceBasePath(
                            self._ied_server_config,
                            self._config.file_service_base_path,
                        )
                    if hasattr(iec61850, "IedServerConfig_setEdition"):
                        iec61850.IedServerConfig_setEdition(
                            self._ied_server_config, self._config.edition
                        )
                    if hasattr(iec61850, "IedServerConfig_enableDynamicDataSetService"):
                        iec61850.IedServerConfig_enableDynamicDataSetService(
                            self._ied_server_config,
                            self._config.enable_dynamic_datasets,
                        )
                    if hasattr(iec61850, "IedServerConfig_enableFileService"):
                        iec61850.IedServerConfig_enableFileService(
                            self._ied_server_config,
                            self._config.enable_file_service,
                        )

            # Create IED server.
            #
            # createWithConfig is the only path that applies the IedServerConfig
            # (max_connections, edition, dynamic datasets, file service). The
            # TLSConfiguration argument is NULL-legal in C and the SWIG typemap
            # now permits None for this function specifically, so we use
            # createWithConfig whenever a config exists — passing self._config.tls
            # (which may be None for a plaintext server). Previously this path
            # required a non-None tls, and ServerConfig had no tls field at all,
            # so every ServerConfig field except port was silently ignored.
            tls = getattr(self._config, "tls", None)
            if self._ied_server_config and hasattr(iec61850, "IedServer_createWithConfig"):
                self._server = iec61850.IedServer_createWithConfig(
                    self._model, tls, self._ied_server_config
                )
            else:
                self._server = iec61850.IedServer_create(self._model)

            if not self._server:
                raise ServerError("Failed to create IedServer")

            # Install connection tracking before the server starts accepting
            # connections (the native enable is refused on a running server).
            if self._track_connections:
                if not hasattr(iec61850, "IedServer_connectionTrackingEnable"):
                    raise ServerError(
                        "Connection tracking is not available in this build of the "
                        "native bindings (requires pyiec61850-ng >= 1.6.2.1)"
                    )
                if not iec61850.IedServer_connectionTrackingEnable(
                    self._server, self._track_max_events
                ):
                    raise ServerError("Failed to enable connection tracking")
                self._tracking_installed = True

            # Start server
            iec61850.IedServer_start(self._server, port)

            if not iec61850.IedServer_isRunning(self._server):
                raise ServerError(
                    f"Server failed to start on port {port} "
                    "(port may be in use or insufficient permissions)"
                )

            # Enable GOOSE publishing if configured
            if self._config.enable_goose_publishing:
                try:
                    iec61850.IedServer_enableGoosePublishing(self._server)
                    logger.info("GOOSE publishing enabled")
                except Exception as e:
                    logger.warning(f"Failed to enable GOOSE publishing: {e}")

            self._running = True
            logger.info(f"IEC 61850 server started on port {port}")

        except AlreadyRunningError:
            # Raised before any allocation; nothing to clean up.
            raise
        except (ModelError, ServerError):
            # Free the half-created native server/config so a failed start
            # (e.g. port in use) doesn't leak a handle per attempt, but keep
            # the loaded model so the caller can fix the problem and retry.
            self._cleanup(destroy_model=False)
            raise
        except Exception as e:
            self._cleanup(destroy_model=False)
            raise ServerError(f"Failed to start server: {e}")

    def stop(self) -> None:
        """
        Stop the IEC 61850 server.

        Safe to call multiple times.
        """
        if not self._running:
            return

        logger.info("Stopping IEC 61850 server")
        self._running = False

        try:
            if self._server:
                iec61850.IedServer_stop(self._server)
        except Exception as e:
            logger.warning(f"Error stopping server: {e}")
        finally:
            self._cleanup()

    def _resolve_attribute(self, reference: str):
        """Look up a data attribute by reference and downcast it.

        ``IedModel_getModelNodeByObjectReference`` returns a base
        ``ModelNode*``; the ``IedServer_update*AttributeValue`` SWIG
        wrappers require an explicit ``DataAttribute*``. The
        ``toDataAttribute`` helper performs the cast; without it every
        update would raise TypeError at the SWIG boundary.
        """
        node = iec61850.IedModel_getModelNodeByObjectReference(self._model, reference)
        if not node:
            return None
        to_da = getattr(iec61850, "toDataAttribute", None)
        return to_da(node) if to_da is not None else node

    def _cleanup(self, destroy_model: bool = True) -> None:
        """Clean up native resources.

        Args:
            destroy_model: When False, the loaded IedModel is preserved so the
                instance can be restarted (used on a failed start()). stop()
                and __del__ pass True for a full teardown.
        """
        self._control_subscribers.clear()
        self._control_handlers.clear()

        # The native disable is refused while the server runs (the tracking
        # handler may be mid-callback on a server thread), so stop first.
        if self._server and self._tracking_installed:
            try:
                if iec61850.IedServer_isRunning(self._server):
                    iec61850.IedServer_stop(self._server)
                if not iec61850.IedServer_connectionTrackingDisable(self._server):
                    logger.warning("Failed to disable connection tracking during cleanup")
            except Exception as e:
                logger.warning(f"Error disabling connection tracking: {e}")
            self._tracking_installed = False

        if self._server:
            try:
                iec61850.IedServer_destroy(self._server)
            except Exception as e:
                logger.warning(f"Error destroying IedServer: {e}")
        self._server = None

        if self._ied_server_config:
            try:
                if hasattr(iec61850, "IedServerConfig_destroy"):
                    iec61850.IedServerConfig_destroy(self._ied_server_config)
            except Exception as e:
                logger.debug("destroying IedServerConfig: %s", e)
        self._ied_server_config = None

        if destroy_model:
            if self._model:
                try:
                    iec61850.IedModel_destroy(self._model)
                except Exception as e:
                    logger.warning(f"Error destroying model: {e}")
            self._model = None
        self._running = False

    def update_boolean(self, reference: str, value: bool) -> None:
        """
        Update a boolean data attribute value.

        Args:
            reference: Full data attribute reference (e.g., "myLD/GGIO1.Ind1.stVal")
            value: Boolean value

        Raises:
            NotRunningError: If server is not running
            UpdateError: If update fails
        """
        if not self._running:
            raise NotRunningError()

        try:
            node = self._resolve_attribute(reference)
            if not node:
                raise UpdateError(reference, "node not found in model")

            iec61850.IedServer_updateBooleanAttributeValue(self._server, node, value)
        except NotRunningError:
            raise
        except UpdateError:
            raise
        except Exception as e:
            raise UpdateError(reference, str(e))

    def update_int32(self, reference: str, value: int) -> None:
        """
        Update an INT32 data attribute value.

        Args:
            reference: Full data attribute reference
            value: Integer value

        Raises:
            NotRunningError: If server is not running
            UpdateError: If update fails
        """
        if not self._running:
            raise NotRunningError()

        try:
            node = self._resolve_attribute(reference)
            if not node:
                raise UpdateError(reference, "node not found in model")

            iec61850.IedServer_updateInt32AttributeValue(self._server, node, value)
        except NotRunningError:
            raise
        except UpdateError:
            raise
        except Exception as e:
            raise UpdateError(reference, str(e))

    def update_float(self, reference: str, value: float) -> None:
        """
        Update a float data attribute value.

        Args:
            reference: Full data attribute reference
            value: Float value

        Raises:
            NotRunningError: If server is not running
            UpdateError: If update fails
        """
        if not self._running:
            raise NotRunningError()

        try:
            node = self._resolve_attribute(reference)
            if not node:
                raise UpdateError(reference, "node not found in model")

            iec61850.IedServer_updateFloatAttributeValue(self._server, node, value)
        except NotRunningError:
            raise
        except UpdateError:
            raise
        except Exception as e:
            raise UpdateError(reference, str(e))

    def update_visible_string(self, reference: str, value: str) -> None:
        """
        Update a visible string data attribute value.

        Args:
            reference: Full data attribute reference
            value: String value

        Raises:
            NotRunningError: If server is not running
            UpdateError: If update fails
        """
        if not self._running:
            raise NotRunningError()

        try:
            node = self._resolve_attribute(reference)
            if not node:
                raise UpdateError(reference, "node not found in model")

            iec61850.IedServer_updateVisibleStringAttributeValue(self._server, node, value)
        except NotRunningError:
            raise
        except UpdateError:
            raise
        except Exception as e:
            raise UpdateError(reference, str(e))

    def update_quality(self, reference: str, quality: int) -> None:
        """
        Update a quality data attribute value.

        Args:
            reference: Full data attribute reference (typically ending in ".q")
            quality: Quality bitstring value

        Raises:
            NotRunningError: If server is not running
            UpdateError: If update fails
        """
        if not self._running:
            raise NotRunningError()

        try:
            node = self._resolve_attribute(reference)
            if not node:
                raise UpdateError(reference, "node not found in model")

            iec61850.IedServer_updateQuality(self._server, node, quality)
        except NotRunningError:
            raise
        except UpdateError:
            raise
        except Exception as e:
            raise UpdateError(reference, str(e))

    def update_timestamp(self, reference: str, timestamp_ms: int) -> None:
        """
        Update a UTC timestamp data attribute value.

        Args:
            reference: Full data attribute reference (typically ending in ".t")
            timestamp_ms: Timestamp in milliseconds since epoch

        Raises:
            NotRunningError: If server is not running
            UpdateError: If update fails
        """
        if not self._running:
            raise NotRunningError()

        try:
            node = self._resolve_attribute(reference)
            if not node:
                raise UpdateError(reference, "node not found in model")

            iec61850.IedServer_updateUTCTimeAttributeValue(self._server, node, timestamp_ms)
        except NotRunningError:
            raise
        except UpdateError:
            raise
        except Exception as e:
            raise UpdateError(reference, str(e))

    def set_control_handler(
        self,
        object_ref: str,
        handler: Callable,
    ) -> None:
        """
        Set a control handler for a controllable data object.

        The handler callback will be invoked by the server when a client
        issues a control command on the specified object.

        Args:
            object_ref: Full data object reference (e.g., "myLD/CSWI1.Pos")
            handler: Callable that receives (control_action, value, test) and
                     returns a ControlHandlerResult — return CONTROL_RESULT_OK
                     to accept the command, CONTROL_RESULT_FAILED to reject, or
                     CONTROL_RESULT_WAITING for asynchronous handling. (Do NOT
                     return the CheckHandlerResult-style CONTROL_ACCEPTED here;
                     that is a different enum.)

        Raises:
            NotRunningError: If server is not running
            ControlHandlerError: If handler setup fails
        """
        if not self._running:
            raise NotRunningError()

        if not callable(handler):
            raise ControlHandlerError("handler must be callable")

        try:
            node = iec61850.IedModel_getModelNodeByObjectReference(self._model, object_ref)
            if not node:
                raise ControlHandlerError(f"control object '{object_ref}' not found in model")

            if not hasattr(iec61850, "ControlSubscriberForPython"):
                # Reporting success here would silently leave client control
                # commands unhandled with no programmatic signal.
                raise ControlHandlerError(
                    "ControlSubscriberForPython not available in this build of the "
                    "native bindings; cannot install a control handler"
                )

            ctrl_sub = iec61850.ControlSubscriberForPython()
            ctrl_sub.setIedServer(self._server)
            ctrl_sub.setControlObject(node)

            ctrl_handler = _PyControlHandler(handler, object_ref)
            ctrl_sub.setControlHandler(ctrl_handler)
            ctrl_sub.subscribe()

            self._control_subscribers[object_ref] = ctrl_sub
            self._control_handlers[object_ref] = ctrl_handler

            logger.info(f"Control handler installed for {object_ref}")

        except NotRunningError:
            raise
        except ControlHandlerError:
            raise
        except Exception as e:
            raise ControlHandlerError(str(e))

    def enable_goose_publishing(self) -> None:
        """
        Enable GOOSE publishing on the server.

        Raises:
            NotRunningError: If server is not running
            ServerError: If enable fails
        """
        if not self._running:
            raise NotRunningError()

        try:
            iec61850.IedServer_enableGoosePublishing(self._server)
            logger.info("GOOSE publishing enabled")
        except Exception as e:
            raise ServerError(f"Failed to enable GOOSE publishing: {e}")

    def disable_goose_publishing(self) -> None:
        """
        Disable GOOSE publishing on the server.

        Raises:
            NotRunningError: If server is not running
            ServerError: If disable fails
        """
        if not self._running:
            raise NotRunningError()

        try:
            iec61850.IedServer_disableGoosePublishing(self._server)
            logger.info("GOOSE publishing disabled")
        except Exception as e:
            raise ServerError(f"Failed to disable GOOSE publishing: {e}")

    def get_number_of_open_connections(self) -> int:
        """
        Get the number of currently open client connections.

        Returns:
            Number of connected clients

        Raises:
            NotRunningError: If server is not running
        """
        if not self._running:
            raise NotRunningError()

        try:
            return iec61850.IedServer_getNumberOfOpenConnections(self._server)
        except Exception as e:
            # Don't silently report a healthy idle server on a native failure.
            raise ServerError(f"Failed to read open connection count: {e}")

    def enable_connection_tracking(self, max_events: int = 256) -> None:
        """
        Enable per-connection tracking for this server.

        Must be called before start(). While enabled, the wrapper mirrors the
        server's client connections in a native, GIL-free registry that
        get_connections() and poll_connection_events() poll — safe even when a
        client connects from the same process (a Python connection callback
        would deadlock on the GIL there).

        Note: tracking occupies the server's single connection-indication
        handler slot, and libiec61850 does not report a disconnect *reason* —
        only the fact and time of connect/disconnect.

        Args:
            max_events: Size of the connect/disconnect event queue polled by
                poll_connection_events(); oldest events are dropped on
                overflow. 0 disables event queueing (get_connections() still
                works).

        Raises:
            AlreadyRunningError: If the server is already running
            ValueError: If max_events is negative
        """
        if self._running:
            raise AlreadyRunningError()
        if max_events < 0:
            raise ValueError("max_events must be >= 0")
        self._track_connections = True
        self._track_max_events = max_events

    def get_connections(self) -> List[ConnectionInfo]:
        """
        List the currently-open client connections.

        Returns:
            One ConnectionInfo (peer/local address, connect time, live
            duration) per open connection; order is unspecified.

        Raises:
            NotRunningError: If server is not running
            ServerError: If connection tracking was not enabled before start()
        """
        if not self._running:
            raise NotRunningError()
        if not self._tracking_installed:
            raise ServerError(
                "Connection tracking is not enabled - call enable_connection_tracking() "
                "before start()"
            )

        count = iec61850.IedServer_connectionTrackingCount(self._server)
        if not isinstance(count, int) or count < 0:
            return []

        connections = []
        for index in range(count):
            record = iec61850.IedServer_connectionTrackingGetEntry(self._server, index)
            info = _parse_connection_record(record)
            if info is not None:
                connections.append(info)
        return connections

    def poll_connection_events(self, max_events: Optional[int] = None) -> List[ConnectionEvent]:
        """
        Drain queued connect/disconnect events (oldest first).

        Args:
            max_events: Maximum number of events to return, or None to drain
                the whole queue.

        Returns:
            ConnectionEvent list; each event carries the connection id, kind
            (CONNECTED/DISCONNECTED), timestamp, and peer address.

        Raises:
            NotRunningError: If server is not running
            ServerError: If connection tracking was not enabled before start()
        """
        if not self._running:
            raise NotRunningError()
        if not self._tracking_installed:
            raise ServerError(
                "Connection tracking is not enabled - call enable_connection_tracking() "
                "before start()"
            )

        events = []
        while max_events is None or len(events) < max_events:
            record = iec61850.IedServer_connectionTrackingPopEvent(self._server)
            if not record:
                break
            event = _parse_connection_event(record)
            if event is not None:
                events.append(event)
        return events

    def lock_data_model(self) -> None:
        """
        Lock the data model for atomic updates.

        Call this before updating multiple values that should be
        consistent, then call unlock_data_model() when done.

        Raises:
            NotRunningError: If server is not running
        """
        if not self._running:
            raise NotRunningError()
        iec61850.IedServer_lockDataModel(self._server)

    def unlock_data_model(self) -> None:
        """
        Unlock the data model after atomic updates.

        Raises:
            NotRunningError: If server is not running
        """
        if not self._running:
            raise NotRunningError()
        iec61850.IedServer_unlockDataModel(self._server)

    def __enter__(self) -> "IedServer":
        """Context manager entry."""
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> bool:
        """Context manager exit - ensures stop and cleanup."""
        self.stop()
        return False

    def __del__(self):
        """Destructor - ensure cleanup."""
        try:
            self.stop()
        except Exception as e:
            logger.debug("stopping server during __del__: %s", e)


# Resolve the SWIG director base at import time (plain object when the native
# extension is absent, matching the pattern in mms/control.py and the other
# handler modules). _PyControlHandler MUST subclass it: otherwise the
# SWIG-generated director properties (_libiec61850_mms_value / _test /
# _control_handler_result) don't exist on the instance, so trigger() reads
# None/False for value and test and the handler's return value never reaches
# the C layer — every client control gets the default result.
_ControlHandlerBase = getattr(iec61850, "ControlHandlerForPython", object)


class _PyControlHandler(_ControlHandlerBase):
    """
    Python-side control handler (SWIG director subclass).

    Receives control actions from the C++ layer and delivers
    them to the Python callback.
    """

    def __init__(self, callback: Callable, object_ref: str):
        super().__init__()
        self._callback = callback
        self._object_ref = object_ref

    def trigger(self):
        """Called by C++ subscriber when a control action arrives."""
        try:
            value = None
            test = False

            try:
                value = self._libiec61850_mms_value
            except Exception as e:
                logger.debug("reading control handler mms value: %s", e)
            try:
                test = self._libiec61850_test
            except Exception as e:
                logger.debug("reading control handler test flag: %s", e)

            if self._callback:
                try:
                    result = self._callback(self._object_ref, value, test)
                    if result is not None:
                        self._libiec61850_control_handler_result = result
                except Exception as e:
                    logger.warning(f"Control handler callback error: {e}")

        except Exception as e:
            logger.warning(f"Control handler error: {e}")
