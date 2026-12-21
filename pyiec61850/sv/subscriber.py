#!/usr/bin/env python3
"""
Sampled Values Subscriber

High-level wrapper for receiving IEC 61850-9-2 Sampled Values
using libiec61850 SVSubscriber and SVReceiver APIs.

Example:
    from pyiec61850.sv import SVSubscriber

    def on_sample(msg):
        print(f"smpCnt={msg.smp_cnt}, values={msg.values}")

    with SVSubscriber("eth0") as sub:
        sub.set_app_id(0x4000)
        sub.set_listener(on_sample)
        sub.start()
        time.sleep(10)
"""

import logging
from datetime import datetime, timezone
from typing import Callable, Optional

try:
    import pyiec61850.pyiec61850 as iec61850

    _HAS_IEC61850 = True
except ImportError:
    _HAS_IEC61850 = False
    iec61850 = None

from .._libload import require_library
from .exceptions import (
    AlreadyStartedError,
    ConfigurationError,
    InterfaceError,
    LibraryNotFoundError,
    SubscriptionError,
)
from .types import SVMessage

logger = logging.getLogger(__name__)


class SVSubscriber:
    """
    High-level Sampled Values subscriber with automatic resource management.

    Wraps libiec61850 SVSubscriber/SVReceiver with proper cleanup
    and Python-friendly callback interface.

    Attributes:
        interface: Network interface name
        is_running: Whether the subscriber is actively receiving

    Example:
        sub = SVSubscriber("eth0")
        sub.set_app_id(0x4000)
        sub.set_listener(my_callback)
        sub.start()
        # ... receive samples ...
        sub.stop()
    """

    def __init__(self, interface: str):
        """
        Initialize SV subscriber.

        Args:
            interface: Network interface name (e.g., "eth0")

        Raises:
            LibraryNotFoundError: If pyiec61850 is not available
            ConfigurationError: If interface is invalid
        """
        require_library(LibraryNotFoundError)

        if not interface:
            raise ConfigurationError("interface", "must not be empty")

        self._interface = interface
        self._receiver = None
        self._subscriber = None
        self._running = False
        self._listener: Optional[Callable] = None
        self._app_id: Optional[int] = None
        self._sv_id: Optional[str] = None
        self._dst_mac: Optional[bytes] = None
        self._sv_handler = None
        self._sv_subscriber_py = None

    @property
    def interface(self) -> str:
        """Return network interface name."""
        return self._interface

    @property
    def is_running(self) -> bool:
        """Check if subscriber is actively receiving."""
        return self._running

    def set_app_id(self, app_id: int) -> None:
        """
        Set APPID filter for received SV streams.

        Required, not optional: libiec61850 matches the APPID exactly, so a
        subscriber with no APPID set (or 0) rejects every standard SV stream
        (standard streams use 0x4000). start() raises if this was never called.

        Args:
            app_id: Application identifier (0-65535)

        Raises:
            ConfigurationError: If app_id is out of range
            AlreadyStartedError: If subscriber is already running
        """
        if self._running:
            raise AlreadyStartedError("Cannot configure while running")
        if not 0 <= app_id <= 0xFFFF:
            raise ConfigurationError("app_id", "must be 0-65535")
        self._app_id = app_id

    def set_sv_id(self, sv_id: str) -> None:
        """
        Set SV ID filter.

        Args:
            sv_id: Sampled Value identifier string

        Raises:
            AlreadyStartedError: If subscriber is already running
        """
        if self._running:
            raise AlreadyStartedError("Cannot configure while running")
        self._sv_id = sv_id

    def set_dst_mac(self, mac: bytes) -> None:
        """
        Set destination MAC address filter.

        Args:
            mac: 6-byte MAC address

        Raises:
            ConfigurationError: If MAC address is invalid
            AlreadyStartedError: If subscriber is already running
        """
        if self._running:
            raise AlreadyStartedError("Cannot configure while running")
        if not isinstance(mac, (bytes, bytearray)) or len(mac) != 6:
            raise ConfigurationError("dst_mac", "must be 6 bytes")
        self._dst_mac = bytes(mac)

    def set_listener(self, callback: Callable) -> None:
        """
        Set callback for received SV messages.

        The callback receives an SVMessage object with decoded sample data.

        Args:
            callback: Callable that takes an SVMessage argument

        Raises:
            AlreadyStartedError: If subscriber is already running (the listener
                is wired into the SWIG director at start(); setting it afterwards
                would silently have no effect)
            ConfigurationError: If callback is not callable
        """
        if self._running:
            raise AlreadyStartedError("Cannot set listener while running")
        if callback is not None and not callable(callback):
            raise ConfigurationError("callback", "must be callable")
        self._listener = callback

    def start(self) -> None:
        """
        Start receiving Sampled Values.

        Creates the SVReceiver, configures the subscriber,
        and begins listening on the network interface.

        Raises:
            AlreadyStartedError: If already running
            SubscriptionError: If subscription setup fails
            InterfaceError: If network interface is not available
        """
        if self._running:
            raise AlreadyStartedError()

        # APPID is an exact-match filter in libiec61850, not optional: leaving
        # it unset (previously defaulted to 0) silently rejects every standard
        # SV stream (which use 0x4000). Require the caller to set it.
        if self._app_id is None:
            raise SubscriptionError(
                "APPID is required (an exact-match filter): call set_app_id() "
                "before start() — e.g. set_app_id(0x4000) for standard streams"
            )

        try:
            # SVSubscriber_create's ethAddr is a uint8_t* with no SWIG typemap,
            # so a Python bytes cannot be passed directly (raises TypeError).
            # When a MAC filter is set, use the SVSubscriber_createWithDstMac
            # helper (six byte args), mirroring GOOSE setDstMac; otherwise pass
            # None (APPID-only filtering).
            if self._dst_mac is not None and hasattr(iec61850, "SVSubscriber_createWithDstMac"):
                m = bytes(self._dst_mac)
                if len(m) != 6:
                    raise SubscriptionError("dst_mac must be exactly 6 bytes")
                self._subscriber = iec61850.SVSubscriber_createWithDstMac(
                    m[0], m[1], m[2], m[3], m[4], m[5], self._app_id
                )
            else:
                if self._dst_mac is not None:
                    logger.warning(
                        "Per-MAC SV filtering requires the SVSubscriber_createWithDstMac "
                        "binding (rebuild wheel); the dst_mac filter is ignored "
                        "(APPID filtering still applies)."
                    )
                self._subscriber = iec61850.SVSubscriber_create(None, self._app_id)
            if not self._subscriber:
                raise SubscriptionError("Failed to create SVSubscriber")

            # Wire the SWIG director so libiec61850's SVUpdateListener callback
            # reaches the Python listener (Python cannot supply a C function
            # pointer). See patches/svHandler.hpp.
            if self._listener and hasattr(iec61850, "SVHandler"):
                self._sv_handler = _PySVHandler(self._listener)
                self._sv_subscriber_py = iec61850.SVSubscriberForPython()
                self._sv_subscriber_py.setLibiec61850SVSubscriber(self._subscriber)
                self._sv_subscriber_py.setEventHandler(self._sv_handler)
                self._sv_subscriber_py.subscribe()

            # Create the receiver and start listening.
            self._receiver = iec61850.SVReceiver_create()
            if not self._receiver:
                raise SubscriptionError("Failed to create SVReceiver")

            iec61850.SVReceiver_setInterfaceId(self._receiver, self._interface)
            iec61850.SVReceiver_addSubscriber(self._receiver, self._subscriber)
            iec61850.SVReceiver_start(self._receiver)

            if not iec61850.SVReceiver_isRunning(self._receiver):
                raise InterfaceError(
                    self._interface, "SVReceiver failed to start (check permissions and interface)"
                )

            self._running = True
            logger.info(f"SV subscriber started on {self._interface}")

        except (AlreadyStartedError, SubscriptionError, InterfaceError):
            raise
        except Exception as e:
            self._cleanup()
            raise SubscriptionError(str(e))

    def stop(self) -> None:
        """
        Stop receiving Sampled Values.

        Stops the receiver and cleans up all resources.
        Safe to call multiple times.
        """
        if not self._running:
            return

        logger.info(f"Stopping SV subscriber on {self._interface}")
        self._running = False

        try:
            if self._receiver:
                iec61850.SVReceiver_stop(self._receiver)
        except Exception as e:
            logger.warning(f"Error stopping SVReceiver: {e}")
        finally:
            self._cleanup()

    def _cleanup(self) -> None:
        """Clean up all native resources (mirrors the GOOSE ordering)."""
        # Sever the director link before destroying the C++ objects.
        if self._sv_subscriber_py:
            try:
                self._sv_subscriber_py.deleteEventHandler()
            except Exception as e:
                logger.debug("could not delete SV event handler: %s", e)

        if self._receiver:
            try:
                iec61850.SVReceiver_destroy(self._receiver)
            except Exception as e:
                logger.warning(f"Error destroying SVReceiver: {e}")
        self._receiver = None
        # Subscriber is destroyed with the receiver — do not double-free.
        self._subscriber = None

        # Prevent SWIG from calling the C++ destructor on the handler (the
        # SVSubscriberForPython already freed it via deleteEventHandler).
        if self._sv_handler is not None and hasattr(self._sv_handler, "thisown"):
            self._sv_handler.thisown = 0
        self._sv_subscriber_py = None
        self._sv_handler = None
        self._running = False

    def __enter__(self) -> "SVSubscriber":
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
            logger.debug("could not stop SV subscriber during __del__: %s", e)


def _decode_asdu(asdu) -> SVMessage:
    """Decode one ``SVSubscriber_ASDU`` into an :class:`SVMessage`.

    Kept as a free function (not a method) so it can be unit-tested with a fake
    ``asdu`` argument — a test must never *assign* a fake to the director's
    ``_libiec61850_sv_asdu`` member, because with the real native present that is
    a typed SWIG setter and a Mock makes the typemap spawn child mocks endlessly.
    Decodes the data set as INT32 samples (matches the INT32 publisher);
    getDataSize returns bytes and each INT32 occupies 4 bytes.
    """
    msg = SVMessage()
    try:
        msg.smp_cnt = iec61850.SVSubscriber_ASDU_getSmpCnt(asdu)
    except Exception as e:
        logger.debug("could not read smpCnt: %s", e)
    try:
        msg.conf_rev = iec61850.SVSubscriber_ASDU_getConfRev(asdu)
    except Exception as e:
        logger.debug("could not read confRev: %s", e)
    # smpSynch is intentionally not read: SVSubscriber_ASDU_getSmpSynch is not
    # exported by the Windows libiec61850 build, so it is %ignore'd in the binding.
    try:
        if hasattr(iec61850, "SVSubscriber_ASDU_getSvId"):
            msg.sv_id = iec61850.SVSubscriber_ASDU_getSvId(asdu)
    except Exception as e:
        logger.debug("could not read svId: %s", e)
    try:
        size = iec61850.SVSubscriber_ASDU_getDataSize(asdu)
        for offset in range(0, size, 4):
            try:
                msg.values.append(iec61850.SVSubscriber_ASDU_getINT32(asdu, offset))
            except Exception:
                break
    except Exception as e:
        logger.debug("could not read data set values: %s", e)
    msg.timestamp = datetime.now(tz=timezone.utc)
    return msg


_SVHandlerBase = getattr(iec61850, "SVHandler", object)


class _PySVHandler(_SVHandlerBase):
    """Python-side SV handler (SWIG director subclass).

    Inherits from SVHandler so libiec61850's SVUpdateListener trampoline can call
    trigger() through the director vtable. trigger() reads the ASDU that the C++
    base stashed just before the call (valid only during the call).
    """

    def __init__(self, callback):
        super().__init__()
        self._callback = callback

    def trigger(self):
        """Called by C++ when an SV ASDU arrives."""
        try:
            msg = _decode_asdu(self._libiec61850_sv_asdu)
            if self._callback:
                self._callback(msg)
        except Exception as e:
            logger.warning(f"SV handler error: {e}")
