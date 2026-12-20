"""One monotonic receive budget per transport frame, independent of idle polls."""

import math
import select
import socket
import time

DEFAULT_FRAME_TIMEOUT = 30.0


def validate_frame_timeout(seconds: float) -> float:
    if (
        isinstance(seconds, bool)
        or not isinstance(seconds, (int, float))
        or not math.isfinite(seconds)
        or seconds <= 0
    ):
        raise ValueError("frame_timeout must be a positive finite number")
    return float(seconds)


class FrameReader:
    def __init__(self, connection: socket.socket, timeout: float):
        self.connection = connection
        self.timeout = validate_frame_timeout(timeout)
        self.deadline: float | None = None

    def recv(self, size: int) -> bytes:
        # Leave the socket timeout alone: HiSLIP may also send SRQ on this socket.
        if self.deadline is not None:
            remaining = self.deadline - time.monotonic()
            if remaining <= 0 or not select.select([self.connection], [], [], remaining)[0]:
                # A socket.timeout would be mistaken for a recoverable idle poll.
                raise ConnectionError("transport frame assembly timed out")
        chunk = self.connection.recv(size)
        if chunk and self.deadline is None:
            self.deadline = time.monotonic() + self.timeout
        return chunk
