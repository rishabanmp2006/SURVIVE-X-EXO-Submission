#!/usr/bin/env python3
"""Request a temporary Mission Control pairing code from the running EXO service."""
from __future__ import annotations

import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import socket
import sys

DEFAULT_SOCKET = Path(
    os.environ.get("EXO_PAIR_SOCKET")
    or (Path(__file__).resolve().parent / ".exo_pair.sock")
)


def request_pairing_code(socket_path: Path, channel: str = "control", timeout: float = 2.0) -> dict:
    """Connect to the local EXO Unix socket and request a single-use pairing code."""
    if channel not in ("control", "crew"):
        raise ValueError("Channel must be 'control' or 'crew'.")
    if not hasattr(socket, "AF_UNIX"):
        raise RuntimeError("Unix domain sockets are unavailable on this platform.")
    if not socket_path.exists():
        raise FileNotFoundError(
            f"Pairing socket not found at {socket_path}. Is exo-v2.service running with Mission Control enabled?"
        )

    payload = json.dumps({"action": "issue", "channel": channel}).encode("utf-8") + b"\n"
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.settimeout(timeout)
        sock.connect(str(socket_path))
        try:
            sock.sendall(payload)
        except BrokenPipeError:
            # The server can reject a peer before consuming the request.
            # Read its queued error response before closing the socket.
            pass
        chunks = []
        while True:
            chunk = sock.recv(1024)
            if not chunk:
                break
            chunks.append(chunk)
            if b"\n" in chunk:
                break

    raw = b"".join(chunks).decode("utf-8").strip()
    if not raw:
        raise RuntimeError("Empty response from EXO pairing IPC.")
    response = json.loads(raw)
    if not response.get("ok"):
        raise RuntimeError(response.get("error") or "Pairing code request failed.")
    return response


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--socket",
        type=Path,
        default=DEFAULT_SOCKET,
        help=f"Path to EXO pairing Unix socket (default: {DEFAULT_SOCKET})",
    )
    parser.add_argument(
        "--channel",
        choices=("control", "crew"),
        default="control",
        help="Target Mission Control endpoint role (default: control)",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Emit JSON output",
    )
    args = parser.parse_args(argv)

    try:
        result = request_pairing_code(args.socket, channel=args.channel)
    except (OSError, ValueError, RuntimeError, json.JSONDecodeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    if args.as_json:
        print(json.dumps(result))
        return 0

    expires_at = datetime.fromtimestamp(result["expires_at"]).strftime("%Y-%m-%d %H:%M:%S")
    print(f"Authorization code : {result['code']}")
    print(f"Endpoint           : {result['channel']}")
    print(f"Expires in         : {result['expires_in']} seconds ({expires_at})")
    print("Note               : Single-use code. Enter in Mission Control to pair.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
