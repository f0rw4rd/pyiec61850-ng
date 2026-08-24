#!/usr/bin/env python3
"""
Server-side client connection monitoring by polling (discussion #23).

Runs an IEC 61850 server with connection tracking enabled and prints,
once a second, every currently connected client (IP:port, connect time,
live duration) plus any connect/disconnect events since the last poll.

Tracking is polling-based on purpose: the registry lives in C and never
touches the GIL, so it also works when a client connects from the same
process (a Python connection callback would deadlock there). Note that
libiec61850 reports no disconnect *reason* — only the fact and time.

Usage:
    python 18_server_connection_monitoring.py <model_cfg> [port]
"""

import sys
import time

from pyiec61850.server import IedServer, ServerConfig, ServerError


def main() -> None:
    if len(sys.argv) < 2:
        print(f"Usage: {sys.argv[0]} <model_cfg> [port]")
        sys.exit(1)

    port = int(sys.argv[2]) if len(sys.argv) > 2 else 102
    with IedServer(sys.argv[1], ServerConfig(port=port)) as server:
        server.enable_connection_tracking(max_events=256)  # before start()
        server.start(port)
        print(f"Server running on port {port}, polling connections (Ctrl+C to stop)")

        try:
            while True:
                for event in server.poll_connection_events():
                    stamp = event.timestamp.strftime("%H:%M:%S")
                    print(f"[{stamp}] #{event.conn_id} {event.kind.value}: {event.peer_address}")

                connections = server.get_connections()
                print(f"open connections: {len(connections)}")
                for conn in connections:
                    print(
                        f"  #{conn.conn_id} {conn.peer_address} -> {conn.local_address}  "
                        f"connected {conn.connected_at:%H:%M:%S}  "
                        f"up {conn.duration.total_seconds():.0f}s"
                    )
                time.sleep(1)
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    try:
        main()
    except ServerError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
    except KeyboardInterrupt:
        sys.exit(130)
