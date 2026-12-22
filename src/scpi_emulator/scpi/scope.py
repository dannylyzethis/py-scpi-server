"""Oscilloscope sampling and measurements shared by command adapters."""

import math
from dataclasses import dataclass

from scpi_emulator.scenario import ScenarioError, StreamNotReady

from .registry import SCPICommandError


@dataclass
class Input:
    scale: float = 1.0
    position: float = 0.0
    coupling: str = "DC"
    enabled: bool = True
    impedance: int = 1000000


@dataclass(frozen=True)
class Record:
    values: tuple[float, ...]
    seconds: float
    scale: float
    origin: float


class Scope:
    def __init__(self, acquisition, count, bandwidth):
        self.acquisition = acquisition
        self.count = count
        self.bandwidth = bandwidth
        self.player = None
        self.reset()
        acquisition.internal_trigger_ready = self._ready
        acquisition.add_trigger_listener(self._trigger)
        acquisition.add_completion_listener(self._complete)

    def reset(self):
        self.acquisition.abort(1)
        self.capture = self.pending = None
        self.inputs = {f"CH{i}": Input() for i in range(1, self.count + 1)}
        self.source = self.edge = self.measure_source = "CH1"
        self.slope = "RISE"
        self.level = 0.0
        self.trigger_mode = "AUTO"
        self.seconds = 0.001
        self.origin = 0.0
        self.mode = "SAMPLE"
        self.wave_format = "ASCII"
        self.byte_order = "MSBFIRST"
        self.wave_points = None
        self.length = 2500
        self.start = 1
        self.stop = None
        self.width = 1
        self.encoding = "ASCII"
        self.measure_type = "FREQUENCY"
        self.completed = 0
        self.event_error = None
        self.acquisition.set_continuous(1, False)
        self.acquisition.set_trigger_source("INT")
        if self.player:
            self.player.reset()

    def attach(self, player):
        self.acquisition.abort(1)
        self.capture = self.pending = None
        self.player = player
        self.event_error = None

    def arm(self):
        if (
            self.trigger_mode != "AUTO"
            and self.edge == "EXT"
            and self.acquisition.trigger_source().value == "INT"
        ):
            self.acquisition.set_trigger_source("EXT", 1)
        self.acquisition.initiate()

    def _ready(self, channel):
        if channel != 1 or self.trigger_mode == "AUTO":
            return True
        if self.edge == "EXT":
            return False
        try:
            samples = self._samples(self.edge, consume=False)
        except SCPICommandError as exc:
            if isinstance(exc.__cause__, StreamNotReady):
                return False
            # Let the capture report the error once and stop continuous mode.
            return True
        return any(
            (a <= self.level < b if self.slope == "RISE" else a >= self.level > b)
            for a, b in zip(samples, samples[1:])
        )

    def _trigger(self, channel):
        if channel != 1:
            return
        self.pending = None
        self.event_error = None
        try:
            records = {name: self._record(name, True) for name in self.inputs}
            if self.player:
                self.player.notify_trigger()
            self.pending = records
        except (ScenarioError, SCPICommandError) as exc:
            self._fail(exc)

    def _fail(self, exc):
        self.event_error = exc.message if isinstance(exc, SCPICommandError) else str(exc)
        self.acquisition.status.error_queue.push(-230, self.event_error)
        self.acquisition.set_continuous(1, False)

    def _complete(self, channel):
        if channel != 1 or self.pending is None:
            return
        self.capture, self.pending = self.pending, None
        self.completed += 1
        if self.player:
            try:
                self.player.notify_operation_complete()
            except ScenarioError as exc:
                self._fail(exc)

    def inspect(self):
        return {
            "channels": self.count,
            "bandwidth_hz": self.bandwidth,
            "source": self.source,
            "record_length": self.length,
            "acquisitions": self.completed,
        }

    def record(self, source, *, consume=True):
        active = self.acquisition.channel().active
        capture = self.capture
        if capture is not None:
            return capture[source]
        if self.event_error:
            raise SCPICommandError(-230, self.event_error)
        if active:
            raise SCPICommandError(-230, "No completed acquisition")
        return self._record(source, consume)

    def _record(self, source, consume):
        return Record(
            tuple(self._samples(source, consume=consume)),
            self.seconds,
            self.inputs[source].scale,
            self.origin,
        )

    def _samples(self, source, *, consume):
        if self.player and source in self.player.stream_names:
            try:
                raw = self.player.read(source) if consume else self.player.peek(source)
                if not isinstance(raw, (list, tuple)) or not 2 <= len(raw) <= 100000:
                    raise ValueError
                values = [float(v) for v in raw]
                if not all(math.isfinite(v) and abs(v) <= 1e12 for v in values):
                    raise ValueError
            except (ValueError, TypeError, OverflowError, ScenarioError) as exc:
                raise SCPICommandError(
                    -230, f"Invalid or unavailable voltage trace for {source}"
                ) from exc
        else:
            step = 2 * math.pi * 1000 * self.seconds * 10 / self.length
            values = [math.sin(i * step) for i in range(self.length)]
        coupling = self.inputs[source].coupling
        if coupling == "GND":
            return [0.0] * len(values)
        if coupling == "AC":
            mean = math.fsum(values) / len(values)
            return [v - mean for v in values]
        return values

    def measure(self, source, kind):
        record = self.record(source)
        values = record.values
        if kind == "MEAN":
            return math.fsum(values) / len(values)
        if kind == "RMS":
            return math.sqrt(math.fsum(v * v for v in values) / len(values))
        if kind == "MAXIMUM":
            return max(values)
        if kind == "MINIMUM":
            return min(values)
        if kind == "AMPLITUDE":
            return (max(values) - min(values)) / 2
        if kind == "PK2PK":
            return max(values) - min(values)
        level = (max(values) + min(values)) / 2
        crossings = [
            i + (level - a) / (b - a)
            for i, (a, b) in enumerate(zip(values, values[1:]))
            if a <= level < b
        ]
        if len(crossings) < 2:
            raise SCPICommandError(-230, "Need two rising crossings")
        period = (
            (crossings[-1] - crossings[0])
            * 10
            * record.seconds
            / len(values)
            / (len(crossings) - 1)
        )
        return period if kind == "PERIOD" else 1 / period
