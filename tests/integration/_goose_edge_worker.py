"""GOOSE receiver frame-length edge cases (runs inside a container).

Captures one genuine frame from the real publisher, stops the publisher, then
replays hand-modified copies of it through a raw socket at the real subscriber:

- exact:     the captured frame unchanged. On loopback frames are not padded,
             so its size is exactly header + APDU length. libiec61850 v1.6.2
             rejected exactly this size (off-by-one, upstream #603), which
             broke all GOOSE reception until the fix shipped in v1.6.3.
- truncated: the last bytes cut off, so the length field overstates the size.
- empty:     the length field claims an empty APDU (the parseGoosePayload OOB
             read fixed upstream as LIB61850-440).
- oversize:  the length field is larger than the frame.

The exact frame must be delivered; none of the malformed ones may be, and the
receiver must still deliver a final genuine frame afterwards (it did not crash
or wedge). Needs CAP_NET_RAW, hence the container.

Prints `EDGE_OK ...` and exits 0 on success; `EDGE_FAIL ...` otherwise.
Usage: python _goose_edge_worker.py [interface]
"""

import socket
import struct
import sys
import time

from pyiec61850.goose import GoosePublisher, GooseSubscriber

IFACE = sys.argv[1] if len(sys.argv) > 1 else "lo"
GOCB = "simpleIOGenericIO/LLN0$GO$gcbAnalogValues"
DATASET = "simpleIOGenericIO/LLN0$AnalogValues"
APPID = 0x1000
ETH_P_GOOSE = 0x88B8
ETH_HEADER = 14  # dst + src + ethertype; loopback frames carry no VLAN tag

received = []


def capture_frame(sniffer: socket.socket, timeout: float = 3.0) -> bytes:
    deadline = time.monotonic() + timeout
    sniffer.settimeout(0.2)
    while time.monotonic() < deadline:
        try:
            frame = sniffer.recv(2048)
        except TimeoutError:
            continue
        if len(frame) > ETH_HEADER + 8 and frame[12:14] == struct.pack("!H", ETH_P_GOOSE):
            return frame
    raise RuntimeError("no GOOSE frame captured")


def with_length(frame: bytes, length: int) -> bytes:
    # The GOOSE length field (APPID, Length, Reserved1, Reserved2, APDU)
    # follows the 2-byte APPID right after the Ethernet header.
    pos = ETH_HEADER + 2
    return frame[:pos] + struct.pack("!H", length) + frame[pos + 2 :]


def deliveries_after(sender: socket.socket, frame: bytes, settle: float = 0.5) -> int:
    before = len(received)
    sender.send(frame)
    time.sleep(settle)
    return len(received) - before


def main() -> int:
    sniffer = socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(ETH_P_GOOSE))
    sniffer.bind((IFACE, 0))
    sender = socket.socket(socket.AF_PACKET, socket.SOCK_RAW)
    sender.bind((IFACE, 0))

    sub = GooseSubscriber(IFACE, GOCB)
    sub.set_app_id(APPID)
    sub.set_listener(received.append)
    sub.start()

    pub = GoosePublisher(IFACE)
    pub.set_go_cb_ref(GOCB)
    pub.set_data_set(DATASET)
    pub.set_app_id(APPID)
    pub.set_conf_rev(1)
    pub.set_time_allowed_to_live(2000)
    pub.start()
    try:
        pub.publish([True, 7, 10.5, "ok"])
        genuine = capture_frame(sniffer)
    finally:
        pub.stop()
    # Let the publisher's own transmissions drain before counting replays.
    time.sleep(0.5)

    declared = struct.unpack("!H", genuine[ETH_HEADER + 2 : ETH_HEADER + 4])[0]
    if len(genuine) != ETH_HEADER + declared:
        print(f"EDGE_FAIL captured frame is padded: size={len(genuine)} declared={declared}")
        return 1

    results = {}
    try:
        results["exact"] = deliveries_after(sender, genuine)
        results["truncated"] = deliveries_after(sender, genuine[:-10])
        results["empty"] = deliveries_after(sender, with_length(genuine[: ETH_HEADER + 8], 8))
        results["oversize"] = deliveries_after(sender, with_length(genuine, declared + 100))
        results["after"] = deliveries_after(sender, genuine)
    finally:
        sub.stop()
        sender.close()
        sniffer.close()

    print(f"EDGE_RESULTS {results}")
    failures = []
    if results["exact"] < 1:
        failures.append("exact-size frame not delivered (#603 off-by-one)")
    for name in ("truncated", "empty", "oversize"):
        if results[name] != 0:
            failures.append(f"malformed {name} frame delivered")
    if results["after"] < 1:
        failures.append("receiver stopped delivering after malformed frames")
    if failures:
        print("EDGE_FAIL " + "; ".join(failures))
        return 1
    print("EDGE_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
