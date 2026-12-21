#!/usr/bin/env python3
"""
IEC 61850 Server Data Types

Data classes for server configuration and runtime data.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Any, Dict, Optional


@dataclass
class ServerConfig:
    """IEC 61850 Server configuration."""

    port: int = 102
    max_connections: int = 5
    file_service_base_path: Optional[str] = None
    edition: int = 2
    enable_dynamic_datasets: bool = True
    enable_file_service: bool = False
    enable_goose_publishing: bool = False
    # Optional native TLSConfiguration handle. When set, the server is created
    # with TLS; either way the IedServerConfig fields above are applied at
    # create time.
    tls: Optional[Any] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "port": self.port,
            "max_connections": self.max_connections,
            "edition": self.edition,
            "enable_dynamic_datasets": self.enable_dynamic_datasets,
            "enable_file_service": self.enable_file_service,
            "enable_goose_publishing": self.enable_goose_publishing,
        }


@dataclass
class ClientConnection:
    """Information about a connected client."""

    client_id: int = 0
    peer_address: str = ""
    authenticated: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "client_id": self.client_id,
            "peer_address": self.peer_address,
            "authenticated": self.authenticated,
        }


class ConnectionEventKind(Enum):
    """Kind of a tracked client connection event."""

    CONNECTED = "connected"
    DISCONNECTED = "disconnected"


@dataclass
class ConnectionInfo:
    """A currently-open client connection (connection tracking).

    Note: libiec61850 does not expose a disconnect *reason*; only the
    fact and time of connect/disconnect are available.
    """

    conn_id: int = 0
    peer_address: str = ""
    local_address: str = ""
    connected_at: Optional[datetime] = None

    @property
    def duration(self) -> Optional[timedelta]:
        """Time since the client connected (live, computed per call)."""
        if self.connected_at is None:
            return None
        return datetime.now(timezone.utc) - self.connected_at

    def to_dict(self) -> Dict[str, Any]:
        duration = self.duration
        return {
            "conn_id": self.conn_id,
            "peer_address": self.peer_address,
            "local_address": self.local_address,
            "connected_at": self.connected_at.isoformat() if self.connected_at else None,
            "duration_seconds": duration.total_seconds() if duration is not None else None,
        }


@dataclass
class ConnectionEvent:
    """A connect/disconnect event from the connection-tracking event queue."""

    conn_id: int = 0
    kind: ConnectionEventKind = ConnectionEventKind.CONNECTED
    timestamp: Optional[datetime] = None
    peer_address: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "conn_id": self.conn_id,
            "kind": self.kind.value,
            "timestamp": self.timestamp.isoformat() if self.timestamp else None,
            "peer_address": self.peer_address,
        }


@dataclass
class DataAttributeInfo:
    """Information about a data attribute in the model."""

    reference: str = ""
    fc: str = ""
    type_name: str = ""
    value: Any = None

    def to_dict(self) -> Dict[str, Any]:
        result = {
            "reference": self.reference,
            "fc": self.fc,
        }
        if self.type_name:
            result["type"] = self.type_name
        if self.value is not None:
            result["value"] = self.value
        return result


# Control handler result constants.
#
# set_control_handler installs a *control* handler, whose callback return value
# is a libiec61850 ControlHandlerResult: FAILED=0, OK=1, WAITING=2. Return
# CONTROL_RESULT_OK to accept a command. (The previous CONTROL_ACCEPTED=0
# constant was wrong twice over: it was a CheckHandlerResult name, and its
# native value is -1 not 0 — a handler returning it reported the command
# FAILED.)
CONTROL_RESULT_FAILED = 0
CONTROL_RESULT_OK = 1
CONTROL_RESULT_WAITING = 2

# CheckHandlerResult constants (for a check/perform-check handler): ACCEPTED=-1,
# then the fault codes. Values match the native CheckHandlerResult enum.
CONTROL_ACCEPTED = -1
CONTROL_HARDWARE_FAULT = 1
CONTROL_TEMPORARILY_UNAVAILABLE = 2
CONTROL_OBJECT_ACCESS_DENIED = 3
CONTROL_OBJECT_UNDEFINED = 4
CONTROL_VALUE_INVALID = 11

# Backwards-compatible check-handler aliases. CHECK_OK is the accept value of a
# CheckHandlerResult (CONTROL_ACCEPTED == -1), not 0.
CHECK_OK = CONTROL_ACCEPTED
CHECK_FAILED = CONTROL_HARDWARE_FAULT
