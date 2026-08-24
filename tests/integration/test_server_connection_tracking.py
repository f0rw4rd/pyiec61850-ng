"""
Integration test: server-side connection tracking (discussion #23).

Spins up ``IedServer`` with ``enable_connection_tracking()`` and connects
``MMSClient`` instances from the SAME process. That is deliberately the
scenario that breaks with a Python connection-indication callback (the
client's blocking connect holds the GIL, the server callback can never
run, and the association is rejected) — the C-side registry must be
completely GIL-free, so the association succeeds and the connection shows
up in ``get_connections()`` / ``poll_connection_events()``.

Like the loopback test, this needs no container runtime — only the
PYIEC61850_INTEGRATION gate and the native extension (with the tracking
symbols; older builds skip).
"""

from __future__ import annotations

import contextlib
import os
import time
import unittest
from datetime import datetime, timezone

from pyiec61850.mms import MMSClient

from ._fixture import _skip_reason
from .test_ied_server_loopback import MODEL_CFG, _free_port

TRACKING_PORT_BASE = 11133


def _poll(predicate, timeout=5.0, interval=0.05):
    """Poll ``predicate`` until it returns a truthy value or timeout expires."""
    deadline = time.monotonic() + timeout
    result = predicate()
    while not result and time.monotonic() < deadline:
        time.sleep(interval)
        result = predicate()
    return result


class TestConnectionTracking(unittest.TestCase):
    """In-process client/server connection tracking round-trips."""

    @classmethod
    def setUpClass(cls) -> None:
        reason = _skip_reason()
        # No container runtime needed here; only respect the integration
        # gate and the extension import check (mirrors the loopback test).
        if reason and "runtime" not in reason:
            raise unittest.SkipTest(reason)
        if not os.path.exists(MODEL_CFG):
            raise unittest.SkipTest(f"model cfg not found: {MODEL_CFG}")

        import pyiec61850.pyiec61850 as native

        if not hasattr(native, "IedServer_connectionTrackingEnable"):
            raise unittest.SkipTest("native bindings predate connection tracking")

        from pyiec61850.server import IedServer, ServerConfig

        cls.port = _free_port(TRACKING_PORT_BASE)
        cls.server = IedServer(MODEL_CFG, ServerConfig(port=cls.port, max_connections=5))
        cls.server.enable_connection_tracking(max_events=64)
        cls.server.start(cls.port)

    @classmethod
    def tearDownClass(cls) -> None:
        srv = getattr(cls, "server", None)
        if srv is not None:
            srv.stop()

    def setUp(self) -> None:
        # Isolate tests from each other: wait until the previous test's
        # clients are fully gone (entry removal and disconnect-event push
        # happen atomically in the native handler, so an empty connection
        # list means every disconnect event is already queued), then drain.
        self.assertTrue(
            _poll(lambda: len(self.server.get_connections()) == 0),
            "previous test's connections did not close",
        )
        self.server.poll_connection_events()

    def test_same_process_connect_is_accepted(self):
        """The association must succeed with tracking enabled (the GIL trap)."""
        client = MMSClient("127.0.0.1", self.port)
        client.connect()  # would raise IED_ERROR_CONNECTION_REJECTED on the callback path
        try:
            self.assertTrue(_poll(lambda: len(self.server.get_connections()) >= 1))
        finally:
            with contextlib.suppress(Exception):
                client.disconnect()

    def test_connection_fields(self):
        client = MMSClient("127.0.0.1", self.port)
        client.connect()
        try:
            conns = _poll(lambda: self.server.get_connections())
            self.assertTrue(conns)
            conn = conns[0]
            self.assertGreater(conn.conn_id, 0)
            self.assertTrue(conn.peer_address.startswith("127.0.0.1:"), conn.peer_address)
            self.assertTrue(conn.local_address.endswith(f":{self.port}"), conn.local_address)
            self.assertIsNotNone(conn.connected_at)
            age = datetime.now(timezone.utc) - conn.connected_at
            self.assertLess(abs(age.total_seconds()), 30)
            self.assertGreaterEqual(conn.duration.total_seconds(), 0)
        finally:
            with contextlib.suppress(Exception):
                client.disconnect()

    def test_connect_disconnect_event_cycle(self):
        client = MMSClient("127.0.0.1", self.port)
        client.connect()

        from pyiec61850.server import ConnectionEventKind

        events = _poll(lambda: self.server.poll_connection_events())
        self.assertTrue(events)
        connected = [e for e in events if e.kind is ConnectionEventKind.CONNECTED]
        self.assertEqual(len(connected), 1)
        conn_id = connected[0].conn_id
        self.assertTrue(connected[0].peer_address.startswith("127.0.0.1:"))

        client.disconnect()

        events = _poll(
            lambda: [
                e
                for e in self.server.poll_connection_events()
                if e.kind is ConnectionEventKind.DISCONNECTED and e.conn_id == conn_id
            ]
        )
        self.assertTrue(events, "no disconnect event for our connection")
        self.assertGreaterEqual(events[0].timestamp, connected[0].timestamp)

    def test_list_empties_after_disconnect(self):
        client = MMSClient("127.0.0.1", self.port)
        client.connect()
        self.assertTrue(_poll(lambda: len(self.server.get_connections()) >= 1))

        client.disconnect()
        self.assertTrue(_poll(lambda: len(self.server.get_connections()) == 0))

    def test_two_clients_two_entries(self):
        c1 = MMSClient("127.0.0.1", self.port)
        c2 = MMSClient("127.0.0.1", self.port)
        c1.connect()
        c2.connect()
        try:
            self.assertTrue(
                _poll(lambda: len(self.server.get_connections()) >= 2),
                "expected two tracked connections",
            )
            conns = self.server.get_connections()
            self.assertEqual(len({c.conn_id for c in conns}), len(conns))
            peers = {c.peer_address for c in conns}
            self.assertEqual(len(peers), len(conns), "peer ports must differ")
        finally:
            for c in (c1, c2):
                with contextlib.suppress(Exception):
                    c.disconnect()


if __name__ == "__main__":
    unittest.main()
