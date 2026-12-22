"""Common oscilloscope commands and the Type A transfer format."""

import struct
from decimal import Decimal

from .acquisition import AcquisitionState
from .output import BinaryResponse
from .registry import CommandSpec, HeaderNode, ParameterSpec, ParameterType, SCPICommandError


def _window(scope, length):
    stop = scope.stop or length
    if not scope.start <= stop <= length:
        raise SCPICommandError(-222, "Data window outside waveform")
    return slice(scope.start - 1, stop)


def _increment(scope, record):
    return record.scale / (25 if scope.width == 1 else 6400)


def _curve(scope):
    if scope.stop is not None or scope.start != 1:
        _window(scope, len(scope.record(scope.source, consume=False).values))
    record = scope.record(scope.source)
    values = record.values
    window = _window(scope, len(values))
    scale = _increment(scope, record)
    return _codes(
        values[window],
        scale,
        scope.width,
        scope.encoding.startswith("S"),
        scope.encoding == "ASCII",
    )


def _codes(values, scale, width, little_endian, ascii_codes=False):
    limit = 1 << (width * 8 - 1)
    codes = [max(-limit, min(limit - 1, round(v / scale))) for v in values]
    if ascii_codes:
        return ",".join(map(str, codes))
    endian = "<" if little_endian else ">"
    dtype = "b" if width == 1 else "h"
    return BinaryResponse(struct.pack(f"{endian}{len(codes)}{dtype}", *codes))


def _preamble(scope):
    record = scope.record(scope.source, consume=False)
    length = len(record.values)
    window = _window(scope, length)
    interval = 10 * record.seconds / length
    return {
        "BYT_Nr": scope.width,
        "BIT_Nr": scope.width * 8,
        "ENCdg": "ASC" if scope.encoding == "ASCII" else "BIN",
        "BN_Fmt": "RI",
        "BYT_Or": "LSB" if scope.encoding.startswith("S") else "MSB",
        "NR_Pt": window.stop - window.start,
        "WFId": f'"{scope.source}"',
        "PT_Fmt": "Y",
        "XINcr": interval,
        "PT_Off": 0,
        "XZEro": record.origin + window.start * interval,
        "XUNit": '"s"',
        "YMUlt": _increment(scope, record),
        "YZEro": 0,
        "YOFf": 0,
        "YUNit": '"V"',
    }


def _wave_points(scope, record):
    points = scope.wave_points or len(record.values)
    if points > len(record.values):
        raise SCPICommandError(-222, "Requested more points than available")
    return points


def _wave_gain(scope, record):
    if scope.wave_format == "ASCII":
        return 1
    return record.scale / (25 if scope.wave_format == "BYTE" else 6400)


def _wave_metadata(scope):
    record = scope.record(scope.source, consume=False)
    code = {"BYTE": 0, "WORD": 1, "ASCII": 4}[scope.wave_format]
    gain = _wave_gain(scope, record)
    return (
        code,
        0,
        _wave_points(scope, record),
        1,
        10 * record.seconds / len(record.values),
        record.origin,
        0,
        gain,
        0,
        0,
    )


def _wave_data(scope):
    if scope.wave_points:
        _wave_points(scope, scope.record(scope.source, consume=False))
    record = scope.record(scope.source)
    values = record.values[: _wave_points(scope, record)]
    if scope.wave_format == "ASCII":
        return ",".join(map(str, values))
    width = 1 if scope.wave_format == "BYTE" else 2
    return _codes(values, _wave_gain(scope, record), width, scope.byte_order == "LSBFIRST")


def register_scope_commands(registry, scope, family):
    def path(header):
        return tuple(
            HeaderNode(token, "channel") if token in ("CH", "CHANnel") else HeaderNode(token)
            for token in header.split(":")
        )

    def query(header, reader):
        registry.register(CommandSpec(path(header), lambda inv: str(reader(inv)), query=True))

    def pair(header, param, reader, writer):
        query(header, reader)

        def write(inv, value):
            if param.type is ParameterType.NUMBER:
                value = float(value.value)
            elif param.type is ParameterType.ENUM:
                value = value.upper()
            writer(inv, value)
            return ""

        registry.register(CommandSpec(path(header), write, (param,)))

    def input_for(inv):
        key = f"CH{inv.indices['channel']}"
        if key not in scope.inputs:
            raise SCPICommandError(-222, "Unavailable oscilloscope input")
        return scope.inputs[key]

    def field(header, param, name, target=lambda inv: scope):
        pair(
            header,
            param,
            lambda inv: getattr(target(inv), name),
            lambda inv, v: setattr(target(inv), name, v),
        )

    def choice(*values):
        return ParameterSpec(ParameterType.ENUM, choices=values)

    def number(low, high, unit):
        return ParameterSpec(
            ParameterType.NUMBER, minimum=Decimal(str(low)), maximum=high, units=frozenset({unit})
        )

    def integer(low, high):
        return ParameterSpec(ParameterType.INTEGER, minimum=low, maximum=high)

    channel = choice(*scope.inputs)
    field("CH:SCAle", number(1e-6, 1000, "V"), "scale", input_for)
    field("CH:POSition", number(-10, 10, "DIV"), "position", input_for)
    field("CH:COUPling", choice("AC", "DC", "GND"), "coupling", input_for)
    pair(
        "SELect:CH",
        ParameterSpec(ParameterType.BOOLEAN),
        lambda inv: int(input_for(inv).enabled),
        lambda inv, v: setattr(input_for(inv), "enabled", v),
    )
    query("CONFIGuration:ANALOg:NUMCHans", lambda inv: scope.count)
    query("CONFIGuration:ANALOg:BANDWidth", lambda inv: scope.bandwidth)
    field("HORizontal:SCAle", number(1e-12, 1000, "S"), "seconds")
    field("HORizontal:MAIn:SCAle", number(1e-12, 1000, "S"), "seconds")
    field("HORizontal:RECOrdlength", integer(2, 100000), "length")
    field("DATa:SOUrce", channel, "source")
    field("DATa:STARt", integer(1, 100000), "start")
    pair(
        "DATa:STOP",
        integer(1, 100000),
        lambda inv: scope.stop or len(scope.record(scope.source, consume=False).values),
        lambda inv, v: setattr(scope, "stop", v),
    )
    field("DATa:WIDth", integer(1, 2), "width")
    field("DATa:ENCdg", choice("ASCii", "RIBinary", "SRIbinary"), "encoding")
    registry.register(CommandSpec(path("CURVe"), lambda inv: _curve(scope), query=True))
    for prefix in ("WFMOutpre", "WFMPre"):
        query(prefix, lambda inv: ";".join(map(str, _preamble(scope).values())))
        for key in _preamble(scope):
            query(f"{prefix}:{key}", lambda inv, k=key: _preamble(scope)[k])

    acq = scope.acquisition
    field("ACQuire:MODE", choice("SAMPle", "PEAKdetect", "HIRes", "AVERage"), "mode")
    field("ACQuire:NUMAVg", integer(1, 1024), "average_count")
    field("ACQuire:POINts", integer(2, 100000), "length")
    pair(
        "ACQuire:STOPAfter",
        choice("SEQuence", "RUNSTop", "STOP"),
        lambda inv: "RUNSTOP" if acq.channel().continuous else "SEQUENCE",
        lambda inv, v: acq.set_continuous(1, v == "RUNSTOP"),
    )

    def run(inv, value):
        if value in ("RUN", "ON", "1"):
            acq.set_trigger_source(acq.trigger_source(), 1)
            scope.arm()
        else:
            acq.abort(1)

    pair(
        "ACQuire:STATE",
        choice("RUN", "STOP", "ON", "OFF", "1", "0"),
        lambda inv: int(acq.channel().active),
        run,
    )
    query("ACQuire:NUMACq", lambda inv: scope.completed)

    def trigger_state(inv):
        state = acq.channel().state
        if state is AcquisitionState.WAITING:
            return "READY"
        return "TRIGGER" if acq.channel().active else "SAVE"

    query("TRIGger:STATE", trigger_state)

    def force(inv):
        acq.trigger(acq.trigger_source(1), 1)
        return ""

    registry.register(CommandSpec(path("TRIGger:FORCe"), force))
    for prefix in ("TRIGger:A", "TRIGger:MAIn"):
        field(prefix + ":MODe", choice("AUTO", "NORMal"), "trigger_mode")
        field(prefix + ":EDGE:SOUrce", choice(*scope.inputs, "EXT"), "edge")
        field(prefix + ":EDGE:SLOpe", choice("RISe", "FALL"), "slope")
        field(prefix + ":LEVel", number(-1000, 1000, "V"), "level")
    field("MEASurement:IMMed:SOUrce", channel, "measure_source")
    pair(
        "MEASurement:STATistics:STATE",
        ParameterSpec(ParameterType.BOOLEAN),
        lambda inv: int(scope.stats_enabled),
        lambda inv, v: setattr(scope, "stats_enabled", v),
    )
    query("MEASurement:STATistics", lambda inv: scope.statistics())
    registry.register(
        CommandSpec(path("MEASurement:STATistics:RESet"), lambda inv: scope.stats.clear() or "")
    )
    query(
        "MEASurement:IMMed:VALue",
        lambda inv: scope.measure(scope.measure_source, scope.measure_type),
    )
    sources = tuple(scope.inputs)
    measurements = {
        key: key.upper()
        for key in (
            "FREQuency",
            "PERIod",
            "MEAN",
            "RMS",
            "MAXImum",
            "MINImum",
            "PK2PK",
            "AMPLitude",
            "RISe",
            "FALL",
            "DUTY",
            "PWIDth",
            "NWIDth",
            "OVERshoot",
        )
    }
    field("MEASurement:IMMed:TYPe", choice(*measurements), "measure_type")
    if family == "B":
        sources += tuple(name.replace("CH", "CHAN") for name in scope.inputs)
        sources += tuple(name.replace("CH", "CHANNEL") for name in scope.inputs)
        field("HORizontal:MAIn:POSition", number(-100, 100, "S"), "origin")
        field("TIMebase:POSition", number(-100, 100, "S"), "origin")
        field("TIMebase:SCALe", number(1e-12, 1000, "S"), "seconds")
        field("CHANnel:SCALe", number(1e-6, 1000, "V"), "scale", input_for)
        field("CHANnel:COUPling", choice("AC", "DC", "GND"), "coupling", input_for)
        pair(
            "CHANnel:DISPlay",
            ParameterSpec(ParameterType.BOOLEAN),
            lambda inv: int(input_for(inv).enabled),
            lambda inv, value: setattr(input_for(inv), "enabled", value),
        )

        def impedance(inv, value):
            if value not in (50, 1000000):
                raise SCPICommandError(-222, "Expected 50 or 1000000 ohms")
            input_for(inv).impedance = int(value)

        for node in ("CH", "CHANnel"):
            pair(
                node + ":IMPedance",
                number(50, 1000000, "OHM"),
                lambda inv: input_for(inv).impedance,
                impedance,
            )
        query("WFMPre:XOFF", lambda inv: _preamble(scope)["XZEro"])

        def start(continuous):
            acq.set_continuous(1, continuous)
            return run(None, "RUN") or ""

        registry.register(CommandSpec(path("RUN"), lambda inv: start(True)))
        registry.register(CommandSpec(path("STOP"), lambda inv: run(inv, "STOP") or ""))
        registry.register(CommandSpec(path("SINGle"), lambda inv: start(False)))
        registry.register(CommandSpec(path("TFORce"), force))
        field("TRIGger:SWEep", choice("AUTO", "NORMal"), "trigger_mode")
        field("TRIGger:LEVel", number(-1000, 1000, "V"), "level")
        pair(
            "TRIGger:EDGE:SLOPe",
            choice("POSitive", "NEGative"),
            lambda inv: "POS" if scope.slope == "RISE" else "NEG",
            lambda inv, v: setattr(scope, "slope", "RISE" if v == "POSITIVE" else "FALL"),
        )
        pair(
            "TRIGger:EDGE:SOURce",
            choice(*sources, "EXT"),
            lambda inv: scope.edge.replace("CH", "CHAN"),
            lambda inv, v: setattr(scope, "edge", "EXT" if v == "EXT" else "CH" + v[-1]),
        )
        pair(
            "WAVeform:SOURce",
            choice(*sources),
            lambda inv: scope.source.replace("CH", "CHAN"),
            lambda inv, v: setattr(scope, "source", "CH" + v[-1]),
        )
        field("WAVeform:FORMat", choice("ASCii", "BYTE", "WORD"), "wave_format")
        field("WAVeform:BYTeorder", choice("LSBfirst", "MSBfirst"), "byte_order")
        pair(
            "WAVeform:POINts",
            integer(1, 100000),
            lambda inv: _wave_metadata(scope)[2],
            lambda inv, v: setattr(scope, "wave_points", v),
        )
        query("WAVeform:PREamble", lambda inv: ",".join(map(str, _wave_metadata(scope))))
        for index, key in enumerate(
            ("XINCrement", "XORigin", "XREFerence", "YINCrement", "YORigin", "YREFerence"), 4
        ):
            query("WAVeform:" + key, lambda inv, i=index: _wave_metadata(scope)[i])
        registry.register(
            CommandSpec(path("WAVeform:DATA"), lambda inv: _wave_data(scope), query=True)
        )
        measurements.update(
            VPP="PK2PK", VRMS="RMS", VAVerage="MEAN", VMAX="MAXIMUM", VMIN="MINIMUM"
        )
    for kind, measurement in measurements.items():
        registry.register(
            CommandSpec(
                path("MEASure:" + kind),
                lambda inv, src, k=measurement: str(
                    scope.measure("CH" + src[-1] if src else scope.source, k)
                ),
                (ParameterSpec(ParameterType.ENUM, required=False, choices=sources),),
                query=True,
            )
        )
