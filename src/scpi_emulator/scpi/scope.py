"""Oscilloscope sampling and measurements shared by command adapters."""

import math
from dataclasses import dataclass
from statistics import median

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
        self.links = {}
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
        self.average_count = 4
        self.acquisition.set_averaging(1, False)
        self.stats_enabled = False
        self.stats = {}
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
        self.stats = {}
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
        count = self.acquisition.channel().averages_completed
        if not count:
            # INIT, RUN, single-shot and continuous rearming all enter here.
            self.acquisition.set_averaging_count(1, self.average_count)
            self.acquisition.set_averaging(1, self.mode == "AVERAGE")
        previous = self.pending if count else None
        self.pending = None
        self.event_error = None
        try:
            records = {name: self._record(name, True) for name in self.inputs}
            if previous:
                for name, record in records.items():
                    old = previous[name]
                    if (len(old.values), old.seconds, old.origin) != (
                        len(record.values),
                        record.seconds,
                        record.origin,
                    ):
                        raise SCPICommandError(-230, "Averaging requires matching time axes")
                    values = tuple(
                        a + (b - a) / (count + 1) for a, b in zip(old.values, record.values)
                    )
                    records[name] = Record(values, record.seconds, record.scale, record.origin)
            if self.player:
                self.player.notify_trigger()
            self.pending = records
        except (ScenarioError, SCPICommandError) as exc:
            self._fail(exc)

    def _fail(self, exc):
        self.event_error = exc.message if isinstance(exc, SCPICommandError) else str(exc)
        self.acquisition.status.error_queue.push(-230, self.event_error)
        self.acquisition.set_continuous(1, False)
        self.acquisition.set_averaging(1, False)

    def _complete(self, channel):
        if channel != 1 or self.pending is None:
            return
        self.capture, self.pending = self.pending, None
        self.completed += 1
        if self.stats_enabled:
            key = self.measure_source, self.measure_type
            try:
                value = self._measure(self.capture[key[0]], key[1])
            except SCPICommandError:
                pass  # A record without the requested edges has no valid observation.
            else:
                n, low, high, mean, m2 = self.stats.get(key, (0, value, value, 0, 0))
                delta = value - mean
                mean += delta / (n + 1)
                self.stats[key] = (
                    n + 1,
                    min(low, value),
                    max(high, value),
                    mean,
                    m2 + delta * (value - mean),
                )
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
        values = self._samples(source, consume=consume)
        size = min(self.length, len(values))
        if self.mode == "HIRES":
            values = [math.fsum(group) / len(group) for group in _groups(values, size)]
        elif self.mode == "PEAKDETECT":
            peaks = []
            for group in _groups(values, size // 2):
                low, high = min(group), max(group)
                peaks.extend((low, high) if group.index(low) <= group.index(high) else (high, low))
            values = peaks
        elif size < len(values):
            values = [values[i * len(values) // size] for i in range(size)]
        return Record(tuple(values), self.seconds, self.inputs[source].scale, self.origin)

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
            depth = self.length * (4 if self.mode in ("HIRES", "PEAKDETECT") else 1)
            dt = self.seconds * 10 / depth
            if source in self.links:
                values = self.links[source].samples(depth, dt, self.origin)
            else:
                step = 2 * math.pi * 1000 * dt
                values = [math.sin(i * step) for i in range(depth)]
        coupling = self.inputs[source].coupling
        if coupling == "GND":
            return [0.0] * len(values)
        if coupling == "AC":
            mean = math.fsum(values) / len(values)
            return [v - mean for v in values]
        return values

    def measure(self, source, kind):
        return self._measure(self.record(source), kind)

    def statistics(self):
        n, low, high, mean, m2 = self.stats.get(
            (self.measure_source, self.measure_type), (0, 0, 0, 0, 0)
        )
        return f"{n},{low},{high},{mean},{math.sqrt(max(0, m2 / n)) if n else 0}"

    @staticmethod
    def _measure(record, kind):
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
        if kind in ("RISE", "FALL", "DUTY", "PWIDTH", "NWIDTH", "OVERSHOOT"):
            return _timing(values, record.seconds * 10 / len(values), kind)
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


def _groups(values, count):
    for i in range(count):
        yield values[i * len(values) // count : (i + 1) * len(values) // count]


def _timing(values, dt, kind):
    mid = (min(values) + max(values)) / 2
    if min(values) == max(values):
        raise SCPICommandError(-230, "Signal has no transition")
    # Floating-point rounding can put the midpoint on the upper rail.
    if mid == max(values):
        mid = min(values)
    low = median(v for v in values if v <= mid)
    high = median(v for v in values if v > mid)
    if kind == "OVERSHOOT":
        return 100 * (max(values) - high) / (high - low)
    if kind in ("FALL", "NWIDTH"):
        values = tuple(-v for v in values)
        low, high = -high, -low
    edge = kind in ("RISE", "FALL")
    start = end = None
    lower = low + (0.1 if edge else 0.5) * (high - low)
    upper = low + 0.9 * (high - low)
    for i, (a, b) in enumerate(zip(values, values[1:])):
        if a <= lower < b:
            t = i + (lower - a) / (b - a)
            if end is not None:
                return 100 * (end - start) / (t - start)
            start = t
        if start is None:
            continue
        if edge and a < upper <= b:
            return (i + (upper - a) / (b - a) - start) * dt
        if not edge and a >= lower > b:
            end = i + (lower - a) / (b - a)
            if kind != "DUTY":
                return (end - start) * dt
    raise SCPICommandError(-230, "Incomplete transition or pulse")
