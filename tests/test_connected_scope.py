import json
import socket
import time
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace

import pytest

from scpi_emulator.bench import BenchComposer, BenchCompositionError, load_bench, loads_bench
from scpi_emulator.drivers import build_driver_catalog
from scpi_emulator.raw_server import SCPIServer
from scpi_emulator.scenario import load_scenario, loads_scenario


@pytest.fixture
def bench():
    return BenchComposer(build_driver_catalog(discover_plugins=False)).compose(
        load_bench("examples/connected-scope.json")
    )


@pytest.mark.parametrize("bad", ["missing", "scope", 1, ""])
def test_invalid_link(bad):
    data = json.loads(Path("examples/connected-scope.json").read_text())
    data["instruments"][0]["configuration"]["ch1_source"] = bad
    with pytest.raises(BenchCompositionError):
        BenchComposer(build_driver_catalog(discover_plugins=False)).compose(
            loads_bench(json.dumps(data))
        )


@pytest.mark.parametrize("start", ["SING", "INIT", "ACQ:STATE RUN"])
def test_capture_average_and_statistics(bench, start):
    scope = bench.instrument("scope").instrument
    player = scope.attach_scenario(load_scenario("examples/scenarios/scope-ch1.json"))
    player.resume()
    q = scope.process_command
    q(f"ACQ:MODE AVER;ACQ:NUMAV 2;MEAS:IMM:TYP PK2PK;MEAS:STAT:STATE ON;{start}")
    assert q("*OPC?") == "1"
    assert float(q("MEAS:VPP?")) == 1.5
    assert player.position("CH1").reads == 2
    q("SING")
    assert q("*OPC?") == "1"
    assert float(q("MEAS:VPP?")) == 1
    assert list(map(float, q("MEAS:STAT?").split(","))) == [2, 1, 1.5, 1.25, 0.25]
    q("MEAS:STAT:RES")
    assert q("MEAS:STAT?").startswith("0,")
    assert q("SYST:ERR?").startswith("0,")


@pytest.mark.parametrize(
    "mode,expected",
    [("SAMP", [0, 0, 0, 0]), ("HIR", [0.5, -0.5, 0.5, -0.5]), ("PEAK", [1, -1, 1, -1])],
)
def test_depth_and_reduction(bench, mode, expected):
    scope = bench.instrument("scope").instrument
    scope.attach_scenario(load_scenario("examples/scenarios/scope-ch1.json")).resume()
    q = scope.process_command
    q(f"ACQ:MODE {mode};ACQ:POIN 4;SING")
    assert q("*OPC?") == "1"
    assert list(map(float, q("WAV:DATA?").split(","))) == expected
    assert float(q("WAV:XINC?")) == 0.0025
    assert q("SYST:ERR?").startswith("0,")


def test_transition_metrics(bench):
    scope = bench.instrument("scope").instrument
    data = json.loads(Path("examples/scenarios/scope-ch1.json").read_text())
    values = [0, 0, 0, 0, 1, 1.2, 1, 1, 0, 0, 0, 0, 1, 1, 1, 1]
    data["streams"]["CH1"]["samples"] = [{"value": values}]
    scope.attach_scenario(loads_scenario(json.dumps(data)))
    q = scope.process_command
    dt = 0.01 / len(values)
    for key, expected in {
        "RISE": 0.8 * dt,
        "FALL": 0.8 * dt,
        "PWID": 4 * dt,
        "NWID": 4 * dt,
        "DUTY": 50,
        "OVER": 20,
    }.items():
        assert float(q(f"MEAS:{key}?")) == pytest.approx(expected)


def test_bus_average_opc_waits_for_both_triggers(bench):
    scope = bench.instrument("scope").instrument
    q = scope.process_command
    q("*ESE 1;*SRE 32;TRIG:SOUR BUS;ACQ:MODE AVER;ACQ:NUMAV 2;SING;*OPC;*TRG")
    deadline = time.monotonic() + 3
    while q("TRIG:STATE?") != "READY" and time.monotonic() < deadline:
        time.sleep(0.005)
    assert q("TRIG:STATE?") == "READY"
    assert int(q("*STB?")) & 96 == 0
    assert q("ACQ:NUMAC?") == "0"
    q("*TRG")
    assert scope.operation_manager.opc_query(timeout=3) == "1"
    assert int(q("*STB?")) & 96 == 96
    assert q("*ESR?") == "1"
    assert q("ACQ:NUMAC?") == "1"


@pytest.mark.parametrize(
    "shape,expected",
    [
        ("RAMP", [-1, -0.5, 0, 0.5]),
        ("TRI", [-1, 0, 1, 0]),
        ("DC", [0, 0, 0, 0]),
        ("PULS", [1, 1, -1, -1]),
    ],
)
def test_generator_shapes(bench, shape, expected):
    g = bench.instrument("gen").instrument.process_command
    q = bench.instrument("scope").instrument.process_command
    g(f"FUNC {shape};OUTP ON")
    q("ACQ:POIN 40;WAV:POIN 4")
    assert list(map(float, q("WAV:DATA?").split(","))) == pytest.approx(expected)
    assert g("SYST:ERR?").startswith("0,")


def test_generator_modulation_and_burst(bench):
    g = bench.instrument("gen").instrument.process_command
    q = bench.instrument("scope").instrument.process_command
    assert float(q("MEAS:VPP?")) == 0
    g("SOUR:FUNC SIN;FREQ 1000;VOLT 4;VOLT:OFFS 1;OUTP ON")
    q("ACQ:POIN 40")

    def wave():
        return list(map(float, q("WAV:DATA?").split(",")))

    assert wave()[:4] == pytest.approx([1, 3, 1, -1])
    g("AM:INT:FREQ 1000;AM:DEPT 50;AM:STAT ON")
    assert wave()[:4] == pytest.approx([1, 4, 1, 0])
    g("AM:STAT OFF;FM:INT:FREQ 1000;FM:DEV 1000;FM:STAT ON")
    assert wave()[1] == pytest.approx(2.08060461)
    g("FM:STAT OFF;BURS:NCYC 1;BURS:STAT ON;TRIG:SOUR BUS;INIT")
    assert wave() == [1] * 40
    g("*TRG")
    assert g("*OPC?") == "1"
    assert wave() == pytest.approx([1, 3, 1, -1] + [1] * 36)
    g("VOLT -1")
    assert g("SYST:ERR?").startswith("-222,")
    assert float(g("VOLT?")) == 4
    g("*RST")
    assert wave() == [0] * 40
    assert g("SYST:ERR?").startswith("0,")


def test_connected_tcp(bench):
    with ExitStack() as stack:

        def connect(name):
            server = SCPIServer(
                bench.instrument(name).instrument,
                SimpleNamespace(web_dashboard=None),
                host="127.0.0.1",
                port=0,
            )
            assert server.start()
            stack.callback(server.stop)
            client = stack.enter_context(
                socket.create_connection((server.host, server.port), timeout=4)
            )
            reader = stack.enter_context(client.makefile("rb"))

            def query(cmd):
                client.sendall(cmd.encode() + b"\n")
                return reader.readline().decode().strip()

            return query

        g, q = connect("gen"), connect("scope")
        assert g("FUNC SQU;FUNC:SQU:DCYC 25;VOLT 4;OUTP ON;*OPC?") == "1"
        assert q("ACQ:POIN 4000;SING;*OPC?") == "1"
        assert float(q("MEAS:DUTY?")) == pytest.approx(25, abs=0.26)
        assert float(q("MEAS:VPP?")) == 4
        assert g("OUTP OFF;*OPC?") == "1"
        assert float(q("MEAS:VPP?")) == 4
        assert q("SING;*OPC?") == "1"
        assert float(q("MEAS:VPP?")) == 0
        assert q("MEAS:RISE?;SYST:ERR?").startswith("-230,")
        assert g("SYST:ERR?").startswith("0,")
