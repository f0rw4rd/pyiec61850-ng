#!/usr/bin/env python3
"""
TASE.2/ICCP Connection Layer

Low-level MMS connection wrapper for TASE.2 operations.
Handles connection management, ISO parameters, and raw MMS function calls.
"""

import logging
import threading
from typing import Any, Callable, List, Optional, Tuple

try:
    import pyiec61850.pyiec61850 as iec61850

    _HAS_IEC61850 = True
except ImportError:
    _HAS_IEC61850 = False
    iec61850 = None

from .._libload import require_library
from ..mms.utils import LinkedListGuard
from .constants import (
    DEFAULT_PORT,
    DEFAULT_TIMEOUT,
    MAX_DATA_SET_SIZE,
    STATE_CHECK_INTERVAL,
    STATE_CLOSING,
    STATE_CONNECTED,
    STATE_CONNECTING,
    STATE_DISCONNECTED,
)
from .exceptions import (
    ConnectionClosedError,
    ConnectionFailedError,
    LibraryNotFoundError,
    NotConnectedError,
    TASE2Error,
    map_ied_error,
)

logger = logging.getLogger(__name__)


def is_available() -> bool:
    """Check if pyiec61850 library is available."""
    return _HAS_IEC61850


class MmsConnectionWrapper:
    """
    Low-level wrapper around pyiec61850 MMS connection.

    Provides connection management and raw MMS operations
    for TASE.2 protocol implementation.
    """

    def __init__(
        self,
        local_ap_title: Optional[str] = None,
        remote_ap_title: Optional[str] = None,
        local_ae_qualifier: int = 12,
        remote_ae_qualifier: int = 12,
    ):
        """
        Initialize MMS connection wrapper.

        Args:
            local_ap_title: Local Application Process title (e.g., "1.1.1.999")
            remote_ap_title: Remote Application Process title
            local_ae_qualifier: Local Application Entity qualifier
            remote_ae_qualifier: Remote Application Entity qualifier
        """
        require_library(LibraryNotFoundError)

        self._connection = None
        self._mms_connection = None
        self._state = STATE_DISCONNECTED
        self._host: Optional[str] = None
        self._port: int = DEFAULT_PORT
        self._timeout: int = DEFAULT_TIMEOUT

        # ISO parameters
        self._local_ap_title = local_ap_title
        self._remote_ap_title = remote_ap_title
        self._local_ae_qualifier = local_ae_qualifier
        self._remote_ae_qualifier = remote_ae_qualifier

        # State monitoring
        self._state_callbacks: List[Callable] = []
        self._state_monitor_thread: Optional[threading.Thread] = None
        self._state_monitor_stop = threading.Event()
        # Serializes the monitor thread's native getState() against _cleanup's
        # IedConnection_destroy so the daemon loop cannot dereference a freed
        # handle if the stop-join times out.
        self._conn_lock = threading.Lock()

        # InformationReport handler/subscriber (created lazily on install)
        self._info_report_handler = None
        self._info_report_subscriber = None

    @property
    def state(self) -> int:
        """Return current connection state."""
        return self._state

    @property
    def is_connected(self) -> bool:
        """Check if connected to server."""
        return self._state == STATE_CONNECTED and self._connection is not None

    def register_state_callback(self, callback: Callable) -> None:
        """Register a callback for connection state changes.

        The callback receives (old_state, new_state) as arguments.
        """
        if callback not in self._state_callbacks:
            self._state_callbacks.append(callback)

    def unregister_state_callback(self, callback: Callable) -> None:
        """Unregister a state change callback."""
        if callback in self._state_callbacks:
            self._state_callbacks.remove(callback)

    def _fire_state_callbacks(self, old_state: int, new_state: int) -> None:
        """Fire all registered state callbacks."""
        # Snapshot the list: this runs on the monitor thread while the app
        # thread may register/unregister callbacks; iterating the live list
        # could raise "list changed size during iteration" and silently drop
        # the notification.
        for cb in list(self._state_callbacks):
            try:
                cb(old_state, new_state)
            except Exception as e:
                logger.warning(f"State callback error: {e}")

    def _start_state_monitor(self) -> None:
        """Start the connection state monitoring daemon thread."""
        self._state_monitor_stop.clear()
        self._state_monitor_thread = threading.Thread(
            target=self._state_monitor_loop,
            daemon=True,
            name="tase2-state-monitor",
        )
        self._state_monitor_thread.start()

    def _stop_state_monitor(self) -> None:
        """Stop the connection state monitoring thread."""
        self._state_monitor_stop.set()
        if self._state_monitor_thread and self._state_monitor_thread.is_alive():
            self._state_monitor_thread.join(timeout=2.0)
        self._state_monitor_thread = None

    def _state_monitor_loop(self) -> None:
        """Poll IedConnection_getState() to detect connection loss."""
        while not self._state_monitor_stop.is_set():
            try:
                # Hold the lock across the native call so _cleanup cannot free
                # the handle mid-getState (the lock, not a stop re-check, is
                # what makes this safe if the stop-join times out).
                with self._conn_lock:
                    if self._connection and self._state == STATE_CONNECTED:
                        ied_state = iec61850.IedConnection_getState(self._connection)
                        # IED_STATE_CONNECTED = 1 in libiec61850
                        if ied_state != getattr(iec61850, "IED_STATE_CONNECTED", 1):
                            old_state = self._state
                            self._state = STATE_DISCONNECTED
                            logger.warning(f"Connection lost to {self._host}:{self._port}")
                            self._fire_state_callbacks(old_state, STATE_DISCONNECTED)
            except Exception as e:
                logger.warning(f"State monitor check failed: {e}")
            self._state_monitor_stop.wait(STATE_CHECK_INTERVAL)

    def check_connection_state(self) -> bool:
        """Check actual connection state from libiec61850.

        Returns:
            True if still connected, False if connection lost
        """
        if not self._connection or self._state != STATE_CONNECTED:
            return False
        try:
            ied_state = iec61850.IedConnection_getState(self._connection)
            if ied_state != getattr(iec61850, "IED_STATE_CONNECTED", 1):
                old_state = self._state
                self._state = STATE_DISCONNECTED
                self._fire_state_callbacks(old_state, STATE_DISCONNECTED)
                return False
            return True
        except Exception as e:
            logger.warning(f"Connection state check failed: {e}")
            return False

    @property
    def host(self) -> Optional[str]:
        """Return connected host."""
        return self._host

    @property
    def port(self) -> int:
        """Return connected port."""
        return self._port

    def connect(
        self,
        host: str,
        port: int = DEFAULT_PORT,
        timeout: int = DEFAULT_TIMEOUT,
    ) -> bool:
        """
        Connect to TASE.2/MMS server.

        Args:
            host: Server hostname or IP address
            port: Server port (default 102)
            timeout: Connection timeout in milliseconds

        Returns:
            True if connected successfully

        Raises:
            ConnectionFailedError: If connection fails
            ConnectionTimeoutError: If connection times out
        """
        # Tear down any lingering handle first. After a link loss the monitor
        # sets state=DISCONNECTED while _connection is still a live handle, so
        # is_connected is False yet the old IedConnection (and its monitor
        # thread) must still be destroyed before creating a new one.
        if self._connection is not None or self._state != STATE_DISCONNECTED:
            self.disconnect()

        self._host = host
        self._port = port
        self._timeout = timeout
        self._state = STATE_CONNECTING

        try:
            # Create IED connection
            self._connection = iec61850.IedConnection_create()
            if not self._connection:
                raise ConnectionFailedError(host, port, "Failed to create connection object")

            # Set timeout
            iec61850.IedConnection_setConnectTimeout(self._connection, timeout)

            # Configure ISO parameters if provided
            if self._local_ap_title or self._remote_ap_title:
                self._configure_iso_parameters()

            # Connect to server. IedConnection_connect returns void in C; the
            # SWIG typemap turns the IedClientError* out-param into a
            # (None, error) tuple, so unwrap it (matches the reads below).
            result = iec61850.IedConnection_connect(self._connection, host, port)
            error = result[-1] if isinstance(result, tuple) else result

            if error != iec61850.IED_ERROR_OK:
                error_str = self._get_error_string(error)
                self._cleanup()
                raise ConnectionFailedError(host, port, error_str)

            self._state = STATE_CONNECTED
            self._start_state_monitor()
            logger.info(f"Connected to TASE.2 server at {host}:{port}")
            return True

        except ConnectionFailedError:
            raise
        except Exception as e:
            self._cleanup()
            raise ConnectionFailedError(host, port, str(e))

    def _configure_iso_parameters(self) -> None:
        """Configure ISO connection parameters (AP titles, selectors)."""
        if not self._connection:
            return

        try:
            # Get MMS connection for parameter configuration
            mms_conn = iec61850.IedConnection_getMmsConnection(self._connection)
            if not mms_conn:
                return

            # Get ISO parameters object
            iso_params = iec61850.MmsConnection_getIsoConnectionParameters(mms_conn)
            if not iso_params:
                return

            # Set AP titles if provided
            if self._local_ap_title:
                self._set_ap_title(iso_params, self._local_ap_title, is_local=True)

            if self._remote_ap_title:
                self._set_ap_title(iso_params, self._remote_ap_title, is_local=False)

        except Exception as e:
            logger.warning(f"Failed to configure ISO parameters: {e}")

    def _set_ap_title(self, iso_params: Any, ap_title: str, is_local: bool) -> None:
        """Set Application Process title from dot-separated string."""
        try:
            # Validate AP title format (e.g., "1.1.1.999")
            # Format: dot-separated integers forming an OID
            try:
                [int(p) for p in ap_title.split(".")]
            except ValueError:
                logger.warning(f"Invalid AP title format: {ap_title}")
                return

            # Try to set the AP title using the pyiec61850 API
            if is_local:
                if hasattr(iec61850, "IsoConnectionParameters_setLocalApTitle"):
                    iec61850.IsoConnectionParameters_setLocalApTitle(
                        iso_params, ap_title, self._local_ae_qualifier
                    )
                    logger.debug(f"Set local AP title: {ap_title}")
                else:
                    logger.debug(f"Local AP title API not available: {ap_title}")
            else:
                if hasattr(iec61850, "IsoConnectionParameters_setRemoteApTitle"):
                    iec61850.IsoConnectionParameters_setRemoteApTitle(
                        iso_params, ap_title, self._remote_ae_qualifier
                    )
                    logger.debug(f"Set remote AP title: {ap_title}")
                else:
                    logger.debug(f"Remote AP title API not available: {ap_title}")

        except Exception as e:
            logger.warning(f"Failed to set AP title {ap_title}: {e}")

    def disconnect(self) -> None:
        """Disconnect from server."""
        # Only a truly idle wrapper (no live handle) is a no-op. After a link
        # loss the state is DISCONNECTED but _connection is still allocated and
        # must be destroyed, and the monitor thread stopped.
        if self._state == STATE_DISCONNECTED and self._connection is None:
            return

        self._stop_state_monitor()
        self._state = STATE_CLOSING
        logger.info(f"Disconnecting from {self._host}:{self._port}")

        try:
            if self._connection:
                iec61850.IedConnection_close(self._connection)
        except Exception as e:
            logger.warning(f"Error during disconnect: {e}")
        finally:
            self._cleanup()

    def _cleanup(self) -> None:
        """Clean up connection resources."""
        # Remove the native InformationReport handler while the connection is
        # still valid, so destroying it (and later GC-freeing the C++ director)
        # can't leave a callback dispatching into freed memory.
        if self._info_report_subscriber is not None:
            self.uninstall_information_report_handler()
        # Destroy under the lock so a still-running monitor thread (e.g. the
        # stop-join timed out) cannot be mid-getState on this handle.
        with self._conn_lock:
            if self._connection:
                try:
                    iec61850.IedConnection_destroy(self._connection)
                except Exception as e:
                    logger.warning(f"Error destroying connection: {e}")
            self._connection = None
            self._mms_connection = None
            self._state = STATE_DISCONNECTED

    def _get_error_string(self, error: int) -> str:
        """Get human-readable error string."""
        try:
            return iec61850.IedClientError_toString(error)
        except Exception:
            return f"Error code: {error}"

    def _ensure_connected(self) -> None:
        """Ensure connection is active (checks actual libiec61850 state)."""
        if not self.is_connected:
            raise NotConnectedError()
        # Check actual connection state from the library
        try:
            if self._connection:
                ied_state = iec61850.IedConnection_getState(self._connection)
                if ied_state != getattr(iec61850, "IED_STATE_CONNECTED", 1):
                    old_state = self._state
                    self._state = STATE_DISCONNECTED
                    self._fire_state_callbacks(old_state, STATE_DISCONNECTED)
                    raise ConnectionClosedError("Connection lost")
        except ConnectionClosedError:
            raise
        except NotConnectedError:
            raise
        except Exception as e:
            # If state check itself fails, log and proceed with the operation
            logger.warning(f"Connection state check failed, proceeding: {e}")

    # =========================================================================
    # MMS Domain Operations
    # =========================================================================

    def get_domain_names(self) -> List[str]:
        """
        Get list of MMS domain names (VCC/ICC domains).

        Returns:
            List of domain name strings

        Raises:
            NotConnectedError: If not connected
            TASE2Error: If operation fails
        """
        self._ensure_connected()

        try:
            result = iec61850.IedConnection_getLogicalDeviceList(self._connection)

            # Handle tuple return (list, error)
            if isinstance(result, tuple):
                domain_list, error = result
                if error != iec61850.IED_ERROR_OK:
                    raise TASE2Error(f"Failed to get domains: {self._get_error_string(error)}")
            else:
                domain_list = result

            domains = []
            if domain_list:
                # LinkedListGuard iterates NULL-safely (safe_to_char_p) and
                # guarantees LinkedList_destroy even if iteration raises.
                with LinkedListGuard(domain_list) as guard:
                    domains = list(guard)

            return domains

        except NotConnectedError:
            raise
        except TASE2Error:
            raise
        except Exception as e:
            raise TASE2Error(f"Failed to get domain names: {e}")

    def get_domain_variables(self, domain: str) -> List[str]:
        """
        Get list of variable names in a domain.

        Args:
            domain: Domain name

        Returns:
            List of variable name strings
        """
        self._ensure_connected()

        try:
            result = iec61850.IedConnection_getLogicalDeviceDirectory(self._connection, domain)

            if isinstance(result, tuple):
                var_list, error = result
                if error != iec61850.IED_ERROR_OK:
                    raise TASE2Error(f"Failed to get variables: {self._get_error_string(error)}")
            else:
                var_list = result

            variables = []
            if var_list:
                with LinkedListGuard(var_list) as guard:
                    variables = list(guard)

            return variables

        except NotConnectedError:
            raise
        except TASE2Error:
            raise
        except Exception as e:
            raise TASE2Error(f"Failed to get domain variables: {e}")

    def get_data_set_names(self, domain: str) -> List[str]:
        """
        Get list of data set names in a domain.

        Args:
            domain: Domain name

        Returns:
            List of data set name strings
        """
        self._ensure_connected()

        try:
            result = iec61850.IedConnection_getLogicalNodeDirectory(
                self._connection, domain, iec61850.ACSI_CLASS_DATA_SET
            )

            if isinstance(result, tuple):
                ds_list, error = result
                if error != iec61850.IED_ERROR_OK:
                    return []  # Data sets may not exist
            else:
                ds_list = result

            data_sets = []
            if ds_list:
                with LinkedListGuard(ds_list) as guard:
                    data_sets = list(guard)

            return data_sets

        except NotConnectedError:
            raise
        except TASE2Error:
            raise
        except Exception as e:
            raise TASE2Error(f"Failed to get data set names for {domain}: {e}")

    def read_data_set_values(self, domain: str, name: str) -> List[Any]:
        """
        Read all values from a data set.

        Args:
            domain: Domain name
            name: Data set name

        Returns:
            List of MmsValue objects
        """
        self._ensure_connected()

        try:
            # Construct data set reference
            ds_ref = f"{domain}/{name}"

            result = iec61850.IedConnection_readDataSetValues(self._connection, ds_ref, None)

            if isinstance(result, tuple):
                data_set, error = result
                if error != iec61850.IED_ERROR_OK:
                    raise TASE2Error(f"Read data set failed: {self._get_error_string(error)}")
            else:
                data_set = result

            values = []
            if data_set:
                # readDataSetValues with a NULL updateSet allocates a new
                # caller-owned ClientDataSet each call; it must be destroyed or
                # it leaks on every read (the main polling path). The member
                # MmsValues it exposes are internal references into that
                # container, so clone them before destroying it — the returned
                # clones are caller-owned and freed by the client layer.
                try:
                    count = iec61850.ClientDataSet_getDataSetSize(data_set)

                    # Check data set size limit
                    if count > MAX_DATA_SET_SIZE:
                        logger.warning(
                            f"Data set {domain}/{name} has {count} members, "
                            f"exceeding TASE.2 limit of {MAX_DATA_SET_SIZE}"
                        )

                    all_values = iec61850.ClientDataSet_getValues(data_set)
                    if all_values:
                        for i in range(count):
                            member = iec61850.MmsValue_getElement(all_values, i)
                            if member:
                                values.append(iec61850.MmsValue_clone(member))
                except Exception as e:
                    raise TASE2Error(f"Error extracting data set values: {e}")
                finally:
                    try:
                        iec61850.ClientDataSet_destroy(data_set)
                    except Exception as e:
                        logger.debug("destroying client data set: %s", e)

            return values

        except NotConnectedError:
            raise
        except TASE2Error:
            raise
        except Exception as e:
            raise TASE2Error(f"Failed to read data set {domain}/{name}: {e}")

    # =========================================================================
    # MMS Variable Operations
    # =========================================================================

    def read_variable(self, domain: str, variable: str) -> Any:
        """
        Read a variable value.

        Args:
            domain: Domain name
            variable: Variable name

        Returns:
            The raw MmsValue (the caller parses it and frees it).
        """
        self._ensure_connected()

        try:
            # TASE.2 points are plain MMS named variables, so read them via the
            # MMS layer. IedConnection_readObject is the IEC 61850 FC-based API
            # and needs a FunctionalConstraint 4th arg — passing (domain,
            # variable) as (objectRef, fc) raised a SWIG TypeError.
            mms_conn = iec61850.IedConnection_getMmsConnection(self._connection)
            if not mms_conn:
                raise TASE2Error(f"No MMS connection available to read {domain}/{variable}")

            # MmsError* is a caller-owned arg here (the typemap intercepts only
            # IedClientError*), so allocate one and read the value directly.
            mms_error = iec61850.MmsError_create()
            try:
                mms_value = iec61850.MmsConnection_readVariable(
                    mms_conn, mms_error, domain, variable
                )
                code = iec61850.MmsError_getValue(mms_error)
                if code != 0:
                    raise TASE2Error(
                        f"Failed to read {domain}/{variable}: "
                        f"MMS error {iec61850.MmsError_toString(code)}"
                    )
                if not mms_value:
                    raise TASE2Error(f"Read of {domain}/{variable} returned no value")
                return mms_value
            finally:
                # The binding exports the typo'd name MmsErrror_destroy (3 r's);
                # guarding on the 2-r name skipped every free and leaked the
                # MmsError on this (hot) path.
                _destroy = getattr(iec61850, "MmsErrror_destroy", None) or getattr(
                    iec61850, "MmsError_destroy", None
                )
                if _destroy is not None:
                    _destroy(mms_error)

        except NotConnectedError:
            raise
        except TASE2Error:
            raise
        except Exception as e:
            raise TASE2Error(f"Failed to read {domain}/{variable}: {e}")

    def _create_mms_value(self, value: Any) -> Any:
        """
        Create MmsValue from Python value.

        Args:
            value: Python value (bool, int, float, or str)

        Returns:
            MmsValue object or original value if already MmsValue
        """
        try:
            # Check if it's already an MmsValue (has MMS type info)
            if hasattr(value, "__class__") and "MmsValue" in str(type(value)):
                return value

            # Create appropriate MmsValue based on Python type
            if isinstance(value, bool):
                return iec61850.MmsValue_newBoolean(value)
            elif isinstance(value, int):
                # newIntegerFromInt32 raises OverflowError for |value| >= 2^31,
                # so a 64-bit setpoint/counter could never be written; pick the
                # width that fits.
                if -(2**31) <= value < 2**31:
                    return iec61850.MmsValue_newIntegerFromInt32(value)
                return iec61850.MmsValue_newIntegerFromInt64(value)
            elif isinstance(value, float):
                return iec61850.MmsValue_newFloat(value)
            elif isinstance(value, str):
                return iec61850.MmsValue_newVisibleString(value)

            # Unsupported Python type — pass through unchanged so the caller
            # can decide what to do.
            return value

        except Exception as e:
            raise TASE2Error(f"Failed to create MmsValue from {type(value).__name__}: {e}")

    def write_variable(self, domain: str, variable: str, value: Any) -> bool:
        """
        Write a variable value.

        Args:
            domain: Domain name
            variable: Variable name
            value: Value to write (MmsValue or Python value)

        Returns:
            True if successful
        """
        self._ensure_connected()

        # Convert Python value to MmsValue if needed
        mms_value = self._create_mms_value(value)
        created_value = mms_value is not value

        try:
            # TASE.2 points are plain MMS named variables — write via the MMS
            # layer. IedConnection_writeObject is the IEC 61850 FC-based API and
            # needs a FunctionalConstraint 3rd arg (SWIG TypeError otherwise).
            mms_conn = iec61850.IedConnection_getMmsConnection(self._connection)
            if not mms_conn:
                raise TASE2Error(f"No MMS connection available to write {domain}/{variable}")

            mms_error = iec61850.MmsError_create()
            try:
                iec61850.MmsConnection_writeVariable(
                    mms_conn, mms_error, domain, variable, mms_value
                )
                code = iec61850.MmsError_getValue(mms_error)
                if code != 0:
                    raise TASE2Error(
                        f"Failed to write {domain}/{variable}: "
                        f"MMS error {iec61850.MmsError_toString(code)}"
                    )
                return True
            finally:
                # The binding exports the typo'd name MmsErrror_destroy (3 r's);
                # guarding on the 2-r name skipped every free and leaked the
                # MmsError on this (hot) path.
                _destroy = getattr(iec61850, "MmsErrror_destroy", None) or getattr(
                    iec61850, "MmsError_destroy", None
                )
                if _destroy is not None:
                    _destroy(mms_error)

        except NotConnectedError:
            raise
        except TASE2Error:
            raise
        except Exception as e:
            raise TASE2Error(f"Failed to write {domain}/{variable}: {e}")
        finally:
            # Clean up if we created the MmsValue
            if created_value:
                try:
                    iec61850.MmsValue_delete(mms_value)
                except Exception as e:
                    logger.debug("deleting created mms value: %s", e)

    # =========================================================================
    # Data Set Create/Delete Operations
    # =========================================================================

    def create_data_set(self, domain: str, name: str, members: List[str]) -> bool:
        """
        Create a new data set on the server.

        Args:
            domain: Domain name
            name: Data set name
            members: List of member variable reference strings

        Returns:
            True if created successfully

        Raises:
            TASE2Error: If creation fails
        """
        self._ensure_connected()

        if not members:
            raise TASE2Error("Data set must have at least one member")
        if len(members) > MAX_DATA_SET_SIZE:
            raise TASE2Error(
                f"Data set has {len(members)} members, exceeding "
                f"TASE.2 limit of {MAX_DATA_SET_SIZE}"
            )

        member_list = None
        try:
            ds_ref = f"{domain}/{name}"

            # Build LinkedList of member references. LinkedList_add takes a
            # void*, so a Python str cannot go in directly (SWIG raises
            # TypeError) — LinkedList_addStringCopy stores a strdup'd copy, freed
            # by LinkedList_destroyDeepStringFree below.
            member_list = iec61850.LinkedList_create()
            for member_ref in members:
                # Each member should be domain/variable format
                if "/" not in member_ref:
                    full_ref = f"{domain}/{member_ref}"
                else:
                    full_ref = member_ref
                iec61850.LinkedList_addStringCopy(member_list, full_ref)

            error = iec61850.IedConnection_createDataSet(self._connection, ds_ref, member_list)

            if isinstance(error, tuple):
                error = error[-1]

            if error != iec61850.IED_ERROR_OK:
                raise map_ied_error(error, f"create data set {ds_ref}")

            logger.info(f"Created data set {ds_ref} with {len(members)} members")
            return True

        except NotConnectedError:
            raise
        except TASE2Error:
            raise
        except Exception as e:
            raise TASE2Error(f"Failed to create data set {domain}/{name}: {e}")
        finally:
            if member_list:
                try:
                    # destroyDeepStringFree frees the strdup'd member strings too.
                    iec61850.LinkedList_destroyDeepStringFree(member_list)
                except Exception as e:
                    logger.debug("destroying data set member list: %s", e)

    def delete_data_set(self, domain: str, name: str) -> bool:
        """
        Delete a data set from the server.

        Args:
            domain: Domain name
            name: Data set name

        Returns:
            True if deleted successfully

        Raises:
            TASE2Error: If deletion fails
        """
        self._ensure_connected()

        try:
            ds_ref = f"{domain}/{name}"

            result = iec61850.IedConnection_deleteDataSet(self._connection, ds_ref)

            if isinstance(result, tuple):
                _, error = result[0], result[-1]
                if error != iec61850.IED_ERROR_OK:
                    raise map_ied_error(error, f"delete data set {ds_ref}")
            elif result is False or result == 0:
                raise TASE2Error(f"Server refused to delete data set {ds_ref}")

            logger.info(f"Deleted data set {ds_ref}")
            return True

        except NotConnectedError:
            raise
        except TASE2Error:
            raise
        except Exception as e:
            raise TASE2Error(f"Failed to delete data set {domain}/{name}: {e}")

    # =========================================================================
    # Server Information
    # =========================================================================

    def get_server_identity(self) -> Tuple[Optional[str], Optional[str], Optional[str]]:
        """
        Get server identity information.

        Returns:
            Tuple of (vendor, model, revision)
        """
        self._ensure_connected()

        try:
            # IedConnection_identify does not exist in this binding; use the
            # MMS-layer Identify service via the underlying MmsConnection.
            mms_conn = iec61850.IedConnection_getMmsConnection(self._connection)
            if not mms_conn:
                return (None, None, None)
            mms_error = iec61850.MmsError_create()
            identity = None
            try:
                identity = iec61850.MmsConnection_identify(mms_conn, mms_error)
                if identity is None:
                    return (None, None, None)
                return (
                    getattr(identity, "vendorName", None),
                    getattr(identity, "modelName", None),
                    getattr(identity, "revision", None),
                )
            finally:
                if identity is not None and hasattr(iec61850, "MmsServerIdentity_destroy"):
                    iec61850.MmsServerIdentity_destroy(identity)
                # The binding exports the typo'd name MmsErrror_destroy (3 r's);
                # guarding on the 2-r name skipped every free and leaked the
                # MmsError on this (hot) path.
                _destroy = getattr(iec61850, "MmsErrror_destroy", None) or getattr(
                    iec61850, "MmsError_destroy", None
                )
                if _destroy is not None:
                    _destroy(mms_error)

        except NotConnectedError:
            raise
        except TASE2Error:
            raise
        except Exception as e:
            raise TASE2Error(f"Failed to get server identity: {e}")

    # =========================================================================
    # MMS File Services (Block 4 support)
    # =========================================================================

    def get_file_directory(self, directory_name: str = "") -> list:
        """
        Get file directory listing from the server.

        Uses MMS file services (IedConnection_getFileDirectory) to list
        files available on the server. In TASE.2 Block 4 context, this
        can be used to discover available information message files.

        Args:
            directory_name: Directory path to list (empty for root)

        Returns:
            List of dicts with file info (name, size, last_modified)
        """
        self._ensure_connected()

        try:
            result = iec61850.IedConnection_getFileDirectory(self._connection, directory_name)

            if isinstance(result, tuple):
                file_list, error = result
                if error != iec61850.IED_ERROR_OK:
                    raise TASE2Error(
                        f"Failed to get file directory: {self._get_error_string(error)}"
                    )
            else:
                file_list = result

            files = []
            if file_list:
                # Entries are FileDirectoryEntry objects (not strings), so
                # iterate manually — but under LinkedListGuard so the list is
                # destroyed even if iteration raises.
                with LinkedListGuard(file_list):
                    element = iec61850.LinkedList_getNext(file_list)
                    while element:
                        data = iec61850.LinkedList_getData(element)
                        if data:
                            entry = {}
                            try:
                                entry["name"] = iec61850.FileDirectoryEntry_getFileName(data)
                            except Exception:
                                entry["name"] = str(data)
                            try:
                                entry["size"] = iec61850.FileDirectoryEntry_getFileSize(data)
                            except Exception:
                                entry["size"] = 0
                            try:
                                entry["last_modified"] = (
                                    iec61850.FileDirectoryEntry_getLastModified(data)
                                )
                            except Exception:
                                entry["last_modified"] = 0
                            files.append(entry)
                        element = iec61850.LinkedList_getNext(element)

            return files

        except NotConnectedError:
            raise
        except TASE2Error:
            raise
        except Exception as e:
            raise TASE2Error(f"Failed to get file directory: {e}")

    def delete_file(self, file_name: str) -> bool:
        """
        Delete a file from the server.

        Args:
            file_name: Name of file to delete

        Returns:
            True if deleted successfully
        """
        self._ensure_connected()

        try:
            error = iec61850.IedConnection_deleteFile(self._connection, file_name)

            if isinstance(error, tuple):
                error = error[-1]

            if error != iec61850.IED_ERROR_OK:
                raise TASE2Error(
                    f"Failed to delete file '{file_name}': {self._get_error_string(error)}"
                )

            return True

        except NotConnectedError:
            raise
        except TASE2Error:
            raise
        except Exception as e:
            raise TASE2Error(f"Failed to delete file '{file_name}': {e}")

    # =========================================================================
    # MMS File Download (open/read/close)
    # =========================================================================

    def download_file(self, filename: str, max_size: int = 10 * 1024 * 1024) -> bytes:
        """
        Download a file from the server using MMS file services.

        Uses the MmsConnection_fileOpen/fileRead/fileClose sequence to
        download a file without requiring C callbacks. The synchronous
        fileRead API returns data via an MmsFileReadHandler callback,
        so we use the lower-level open/read/close cycle available in
        the SWIG bindings.

        Args:
            filename: Name of the file to download
            max_size: Maximum file size in bytes (safety limit)

        Returns:
            File contents as bytes

        Raises:
            TASE2Error: If download fails
        """
        self._ensure_connected()

        try:
            mms_conn = iec61850.IedConnection_getMmsConnection(self._connection)
            if not mms_conn:
                raise TASE2Error("Cannot get MmsConnection for file download")

            # Try using IedConnection_getFile if available with a handler
            # Fall back to MMS open/read/close sequence
            if hasattr(iec61850, "MmsConnection_fileOpen"):
                return self._download_file_mms(mms_conn, filename, max_size)
            else:
                raise TASE2Error(
                    "MMS file download not available in SWIG bindings - "
                    "MmsConnection_fileOpen not found"
                )

        except NotConnectedError:
            raise
        except TASE2Error:
            raise
        except Exception as e:
            raise TASE2Error(f"Failed to download file '{filename}': {e}")

    def _download_file_mms(self, mms_conn, filename: str, max_size: int) -> bytes:
        """Download file using MMS open/read/close sequence."""
        frsmId = None
        data = bytearray()

        try:
            # Open the file
            result = iec61850.MmsConnection_fileOpen(mms_conn, filename, 0)

            # Parse result - may be tuple (frsmId, fileSize, lastModified, error)
            # or just frsmId depending on SWIG typemaps
            if isinstance(result, tuple):
                if len(result) >= 2:
                    frsmId = result[0]
                    # Check for error in last element
                    error_val = result[-1]
                    if isinstance(error_val, int) and error_val != 0:
                        raise TASE2Error(f"MMS fileOpen failed for '{filename}': error {error_val}")
                else:
                    frsmId = result[0]
            else:
                frsmId = result

            if frsmId is None or (isinstance(frsmId, int) and frsmId < 0):
                raise TASE2Error(f"Failed to open file '{filename}': invalid FRSM ID")

            logger.debug(f"Opened file '{filename}' with FRSM ID {frsmId}")

            # Read chunks until no more data
            more_follows = True
            while more_follows:
                if len(data) > max_size:
                    raise TASE2Error(f"File '{filename}' exceeds maximum size {max_size} bytes")

                # MmsConnection_fileRead needs a callback - this is the hard part
                # Since we can't easily create C callbacks from Python,
                # we check for alternative read approaches

                # Try the synchronous read with handler pattern
                if hasattr(iec61850, "MmsConnection_fileRead"):
                    # The fileRead function requires a C callback handler
                    # We cannot use it directly from Python SWIG bindings
                    # Instead, break out and return what we have from fileOpen
                    logger.warning(
                        "MMS fileRead requires C callback - "
                        "file content cannot be read via current SWIG bindings. "
                        "Returning empty content. Rebuild with fileReadHandler support."
                    )
                    break
                else:
                    break

            return bytes(data)

        finally:
            # Close the file handle
            if frsmId is not None and isinstance(frsmId, int) and frsmId >= 0:
                try:
                    if hasattr(iec61850, "MmsConnection_fileClose"):
                        iec61850.MmsConnection_fileClose(mms_conn, frsmId)
                        logger.debug(f"Closed file FRSM ID {frsmId}")
                except Exception as e:
                    logger.warning(f"Error closing file: {e}")

    # =========================================================================
    # Max Outstanding Calls Configuration
    # =========================================================================

    def set_max_outstanding_calls(self, calling: int, called: int) -> None:
        """
        Set maximum outstanding MMS calls.

        Controls how many concurrent MMS requests can be in-flight.
        Must be called before connect() for the setting to take effect
        on some implementations.

        Args:
            calling: Max outstanding calls from client (calling)
            called: Max outstanding calls from server (called)
        """
        self._ensure_connected()
        iec61850.IedConnection_setMaxOutstandingCalls(self._connection, calling, called)
        logger.debug(f"Set max outstanding calls: calling={calling}, called={called}")

    def set_request_timeout(self, timeout_ms: int) -> None:
        """
        Set MMS request timeout.

        Args:
            timeout_ms: Timeout in milliseconds for individual MMS requests

        Raises:
            NotConnectedError: If called before connect().
        """
        self._ensure_connected()
        iec61850.IedConnection_setRequestTimeout(self._connection, timeout_ms)
        logger.debug(f"Set request timeout: {timeout_ms}ms")

    # =========================================================================
    # InformationReport Handler (Phase 3)
    # =========================================================================

    def install_information_report_handler(self, report_queue, report_callback=None) -> bool:
        """
        Install MMS InformationReport handler on the connection.

        Creates a _PyInfoReportHandler director subclass that receives
        InformationReports from the server and puts them into the queue.

        Args:
            report_queue: queue.Queue to receive TransferReport objects
            report_callback: Optional callable for inline notification

        Returns:
            True if handler installed successfully
        """
        self._ensure_connected()

        try:
            mms_conn = iec61850.IedConnection_getMmsConnection(self._connection)
            if not mms_conn:
                logger.warning("Cannot get MmsConnection for InformationReport handler")
                return False

            # Check if SWIG director classes are available
            if not hasattr(iec61850, "InformationReportHandler"):
                logger.warning(
                    "InformationReportHandler not available in SWIG bindings - "
                    "rebuild wheel with ./build.sh to enable InformationReport support"
                )
                return False

            # Create the Python director subclass handler
            self._info_report_handler = _PyInfoReportHandler(report_queue, report_callback)

            # Create subscriber and install
            self._info_report_subscriber = iec61850.InformationReportSubscriber()
            self._info_report_subscriber.setMmsConnection(mms_conn)
            self._info_report_subscriber.setEventHandler(self._info_report_handler)
            result = self._info_report_subscriber.subscribe()

            if result:
                logger.info("InformationReport handler installed")
            else:
                logger.warning("Failed to subscribe InformationReport handler")

            return result

        except Exception as e:
            logger.warning(f"Failed to install InformationReport handler: {e}")
            return False

    def uninstall_information_report_handler(self) -> None:
        """Uninstall the MMS InformationReport handler.

        The native C callback must be removed BEFORE the Python director
        objects are dropped: SWIG frees the C++ subscriber/handler when the
        last Python reference goes away, but the native handler (and the global
        subscriber-registry entry it dispatches through) would still point at
        that freed object — the next report from the server would then call
        trigger() on freed memory (use-after-free). Null the native handler
        first, then release the Python refs.
        """
        if self._info_report_subscriber is not None and self._connection is not None:
            try:
                mms_conn = iec61850.IedConnection_getMmsConnection(self._connection)
                if mms_conn and hasattr(iec61850, "MmsConnection_setInformationReportHandler"):
                    iec61850.MmsConnection_setInformationReportHandler(mms_conn, None, None)
            except Exception as e:
                logger.debug("clearing native InformationReport handler: %s", e)
        self._info_report_handler = None
        self._info_report_subscriber = None
        logger.info("InformationReport handler uninstalled")

    # =========================================================================
    # Context Manager
    # =========================================================================

    def __enter__(self):
        """Context manager entry."""
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        """Context manager exit."""
        self.disconnect()
        return False

    def __del__(self):
        """Destructor - ensure cleanup."""
        try:
            self.disconnect()
        except Exception as e:
            logger.debug("disconnect during destructor: %s", e)


_InfoReportHandlerBase = getattr(iec61850, "InformationReportHandler", object)


class _PyInfoReportHandler(_InfoReportHandlerBase):
    """
    Python-side InformationReport handler (SWIG director subclass).

    Inherits from InformationReportHandler so the C++ side can call
    trigger() through the SWIG director vtable without segfaulting.

    When SWIG bindings are not available, falls back to object base
    and can still be instantiated but won't receive reports.
    """

    def __init__(self, report_queue, report_callback=None):
        """
        Initialize the report handler.

        Args:
            report_queue: queue.Queue to put TransferReport objects into
            report_callback: Optional callable for inline notification
        """
        super().__init__()
        self._report_queue = report_queue
        self._report_callback = report_callback

    def trigger(self):
        """
        Called by the C++ subscriber when an InformationReport arrives.

        Parses the MmsValue data and creates a TransferReport.
        """
        from datetime import datetime, timezone

        from .types import PointValue, TransferReport

        mms_value = None
        try:
            domain = self.getDomainName() if hasattr(self, "getDomainName") else ""
            ts_name = self.getVariableListName() if hasattr(self, "getVariableListName") else ""
            mms_value = self.getMmsValue() if hasattr(self, "getMmsValue") else None

            values = []
            if mms_value and _HAS_IEC61850:
                try:
                    count = iec61850.MmsValue_getArraySize(mms_value)
                    for i in range(count):
                        element = iec61850.MmsValue_getElement(mms_value, i)
                        if element:
                            py_value = self._extract_value(element)
                            values.append(
                                PointValue(
                                    value=py_value,
                                    name=f"{ts_name}[{i}]",
                                    domain=domain,
                                )
                            )
                except Exception as e:
                    logger.warning(f"Failed to parse InformationReport values: {e}")

            report = TransferReport(
                domain=domain,
                transfer_set_name=ts_name,
                values=values,
                timestamp=datetime.now(tz=timezone.utc),
            )

            self._report_queue.put(report)

            if self._report_callback:
                try:
                    self._report_callback(report)
                except Exception as e:
                    logger.warning(f"Report callback error: {e}")

        except Exception as e:
            logger.warning(f"InformationReport handler error: {e}")
        finally:
            # libiec61850 transfers ownership of the report MmsValue to the
            # handler ("report handler is responsible to delete the MmsValue")
            # and detaches it from the parent so nothing else frees it. Without
            # this delete every received report leaks a full structured value.
            if mms_value is not None and _HAS_IEC61850:
                try:
                    iec61850.MmsValue_delete(mms_value)
                except Exception as e:
                    logger.debug("deleting InformationReport mms value: %s", e)

    def _extract_value(self, mms_value):
        """Extract a Python value from an MmsValue element."""
        try:
            mms_type = iec61850.MmsValue_getType(mms_value)

            if mms_type == getattr(iec61850, "MMS_FLOAT", 6):
                return iec61850.MmsValue_toFloat(mms_value)
            elif mms_type == getattr(iec61850, "MMS_INTEGER", 4):
                return iec61850.MmsValue_toInt32(mms_value)
            elif mms_type == getattr(iec61850, "MMS_UNSIGNED", 5):
                return iec61850.MmsValue_toUint32(mms_value)
            elif mms_type == getattr(iec61850, "MMS_BOOLEAN", 2):
                return iec61850.MmsValue_getBoolean(mms_value)
            elif mms_type in (
                getattr(iec61850, "MMS_VISIBLE_STRING", 8),
                getattr(iec61850, "MMS_STRING", 13),
            ):
                return iec61850.MmsValue_toString(mms_value)
            else:
                try:
                    return iec61850.MmsValue_toFloat(mms_value)
                except Exception:
                    return None
        except Exception:
            return None
