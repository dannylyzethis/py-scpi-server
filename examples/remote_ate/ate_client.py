"""Select a DUT scenario remotely, run measurements, and reproduce a fault."""

from __future__ import annotations

import argparse
import json
import socket
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

HERE = Path(__file__).resolve().parent


def request_json(url, *, token=None, csrf=None, method="GET", payload=None):
    headers = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if csrf:
        headers["X-SCPI-CSRF"] = csrf
    data = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload).encode()
    with urlopen(Request(url, data=data, headers=headers, method=method), timeout=5) as response:
        return json.load(response)


def scpi(connection: socket.socket, command: str) -> str:
    connection.sendall((command + "\n").encode())
    return connection.recv(4096).decode().strip() if "?" in command else ""


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--api", default="http://127.0.0.1:18081/api")
    parser.add_argument("--token")
    parser.add_argument("--scpi-port", type=int, default=15025)
    args = parser.parse_args()

    csrf = request_json(f"{args.api}/session", token=args.token)["csrf_token"]
    scenario = json.loads((HERE / "dut-cycle.json").read_text(encoding="utf-8"))
    request_json(
        f"{args.api}/scenario/dmm1",
        token=args.token,
        csrf=csrf,
        method="PUT",
        payload={"scenario": scenario},
    )
    request_json(
        f"{args.api}/scenario/dmm1/start",
        token=args.token,
        csrf=csrf,
        method="POST",
        payload={"reset": True},
    )
    with socket.create_connection(
        (urlsplit(args.api).hostname, args.scpi_port), timeout=2
    ) as connection:
        print("ID:", scpi(connection, "*IDN?"))
        print("DUT readings:", [float(scpi(connection, "READ?")) for _ in range(3)])

    # The server may still be processing the TCP disconnect. Only retry a
    # rejected mutation, never an ambiguous timeout that might queue two errors.
    deadline = time.monotonic() + 2
    while True:
        try:
            request_json(
                f"{args.api}/scenario/dmm1/fault",
                token=args.token,
                csrf=csrf,
                method="POST",
                payload={"code": -222, "message": "simulated DUT overvoltage"},
            )
            break
        except HTTPError as exc:
            exc.close()
            if exc.code != 409:
                raise
            if time.monotonic() >= deadline:
                raise SystemExit("DMM is busy. Close other SCPI clients and retry.") from exc
            time.sleep(0.05)

    # Opening a new TCP session would clear the injected error.
    def console_query(command):
        return request_json(
            f"{args.api}/send_command/dmm1",
            token=args.token,
            csrf=csrf,
            method="POST",
            payload={"command": command},
        )["response"]

    status = int(console_query("*STB?"))
    print("Status byte after fault:", status)
    if not status & 4:
        raise SystemExit("Expected the error queue bit in *STB?.")
    error = console_query("SYST:ERR?")
    print("Injected error:", error)
    if error.partition(",")[0] != "-222":
        raise SystemExit("Expected SCPI error -222.")
    print("Playback:", request_json(f"{args.api}/scenario/dmm1", token=args.token))


if __name__ == "__main__":
    main()
