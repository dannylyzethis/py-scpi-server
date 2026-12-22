"""Deterministic voltage output sampled on the receiving scope's time grid."""

import math
from dataclasses import asdict, dataclass, replace
from decimal import Decimal

from .acquisition import AcquisitionState
from .registry import CommandSpec, HeaderNode, ParameterSpec, ParameterType


@dataclass(frozen=True)
class Output:
    enabled: bool = False
    shape: str = "SINUSOID"
    frequency: float = 1000.0
    amplitude: float = 2.0
    offset: float = 0.0
    phase: float = 0.0
    duty: float = 50.0
    am: bool = False
    depth: float = 50.0
    am_frequency: float = 100.0
    fm: bool = False
    deviation: float = 100.0
    fm_frequency: float = 100.0
    burst: bool = False
    cycles: int = 1

    def voltage(self, t):
        if self.burst and not 0 <= t < self.cycles / self.frequency:
            return self.offset
        phase = self.frequency * t + self.phase / 360
        if self.fm:
            phase += (
                self.deviation
                * math.sin(math.tau * self.fm_frequency * t)
                / (math.tau * self.fm_frequency)
            )
        phase %= 1
        if self.shape == "SINUSOID":
            value = math.sin(math.tau * phase)
        elif self.shape in ("SQUARE", "PULSE"):
            value = 1 if phase < self.duty / 100 else -1
        elif self.shape == "RAMP":
            value = 2 * phase - 1
        elif self.shape == "TRIANGLE":
            value = 1 - 4 * abs(phase - 0.5)
        else:
            return self.offset
        if self.am:
            value *= 1 + self.depth / 100 * math.sin(math.tau * self.am_frequency * t)
        return self.offset + self.amplitude / 2 * value


class SignalGenerator:
    def __init__(self, registry, acquisition):
        self.acquisition = acquisition
        self.reset()
        acquisition.add_trigger_listener(self._trigger)
        boolean = ParameterSpec(ParameterType.BOOLEAN)

        def number(low, high, unit):
            return ParameterSpec(
                ParameterType.NUMBER,
                minimum=Decimal(str(low)),
                maximum=high,
                units=frozenset({unit}),
            )

        def pair(header, key, param):
            path = tuple(HeaderNode(name) for name in header.split(":"))

            def read(inv):
                value = getattr(self.output, key)
                return str(int(value) if isinstance(value, bool) else value)

            def write(inv, value):
                if param.type is ParameterType.NUMBER:
                    value = float(value.value)
                if param.type is ParameterType.ENUM:
                    value = value.upper()
                self.output = replace(self.output, **{key: value})
                if key in ("burst", "enabled"):
                    self.fired = False
                return ""

            registry.register(CommandSpec(path, read, query=True))
            registry.register(CommandSpec(path, write, (param,)))

        pair("OUTPut", "enabled", boolean)
        pair("OUTPut:STATe", "enabled", boolean)
        for prefix in ("", "SOURce:"):
            pair(
                prefix + "FUNCtion",
                "shape",
                ParameterSpec(
                    ParameterType.ENUM,
                    choices=("SINusoid", "SQUare", "PULSe", "RAMP", "TRIangle", "DC"),
                ),
            )
            pair(prefix + "FREQuency", "frequency", number(0.000001, 50000000, "HZ"))
            pair(prefix + "VOLTage", "amplitude", number(0, 20, "V"))
            pair(prefix + "VOLTage:OFFSet", "offset", number(-10, 10, "V"))
            pair(prefix + "PHASe", "phase", number(-360, 360, "DEG"))
            for shape in ("SQUare", "PULSe"):
                pair(prefix + "FUNCtion:" + shape + ":DCYCle", "duty", number(0.01, 99.99, "PCT"))
            for mode in ("AM", "FM"):
                pair(prefix + mode + ":STATe", mode.lower(), boolean)
                pair(
                    prefix + mode + ":INTernal:FREQuency",
                    mode.lower() + "_frequency",
                    number(0.001, 1000000, "HZ"),
                )
            pair(prefix + "AM:DEPTh", "depth", number(0, 100, "PCT"))
            pair(prefix + "FM:DEViation", "deviation", number(0, 50000000, "HZ"))
            pair(prefix + "BURSt:STATe", "burst", boolean)
            pair(
                prefix + "BURSt:NCYCles",
                "cycles",
                ParameterSpec(ParameterType.INTEGER, minimum=1, maximum=1000000),
            )

    def reset(self):
        self.output = Output()
        self.fired = False
        self.acquisition.set_trigger_source("INT")

    def _trigger(self, channel):
        if channel == 1:
            self.fired = True

    def inspect(self):
        return asdict(self.output)

    def samples(self, count, dt, origin):
        output = self.output
        channel = self.acquisition.channel()
        if not output.enabled:
            return [0.0] * count
        if output.burst and (
            not self.fired
            or channel.state is AcquisitionState.ABORTED
            or (channel.active and not channel.trigger_received)
        ):
            return [output.offset] * count
        return [output.voltage(origin + i * dt) for i in range(count)]
