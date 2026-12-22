import socket
import struct
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from scpi_emulator.bench import BenchComposer, load_bench
from scpi_emulator.drivers import CatalogError, InstrumentRequest, ScopeDriver, build_driver_catalog
from scpi_emulator.raw_server import SCPIServer
from scpi_emulator.scenario import load_scenario, loads_scenario


@pytest.fixture
def scope():
    return ScopeDriver().create_instrument(
        InstrumentRequest("scope1", "scope-a-2-channel", serial_number="A01")
    )


def test_catalog_and_channels(scope):
    bench = BenchComposer(build_driver_catalog(discover_plugins=False)).compose(
        load_bench("examples/scope-a-bench.json")
    )
    four = bench.instrument("scope1").instrument
    assert four.process_command("CONFIG:ANALO:NUMCH?") == "4"
    assert four.process_command("CONFIG:ANALO:BANDW?") == "200000000"
    assert four.process_command("CH4:SCA?") == "1.0"
    assert scope.process_command("*IDN?").split(",")[2] == "A01"
    q = scope.process_command
    q("CH2:SCALE 2")
    q("CH3:SCA 1")
    assert q("SYST:ERR?").startswith("-222,")
    q("*CLS")
    assert q("CH2:SCA?") == "2.0"
    assert q("CH1:SCA?") == "1.0"
    q("*RST")
    assert q("CH2:SCA?") == "1.0"
    with pytest.raises(CatalogError):
        ScopeDriver().create_instrument(
            InstrumentRequest("bad", "scope-a-2-channel", configuration={"bandwidth_hz": 0})
        )


def test_waveform_and_measurements(scope):
    q = scope.process_command
    assert float(q("MEAS:FREQ? CH1")) == pytest.approx(1000)
    assert float(q("MEAS:RMS?")) == pytest.approx(2**-0.5)
    q("MEASU:IMM:TYP PK2PK")
    assert float(q("MEASU:IMM:VAL?")) == pytest.approx(2, abs=0.001)
    q("CH1:COUP GND")
    assert float(q("MEAS:RMS?")) == 0
    assert q("SYST:ERR?").startswith("0,")


@pytest.mark.parametrize(
    "encoding,width,fmt", [("RIB", 1, ">4b"), ("RIBINARY", 2, ">4h"), ("SRIB", 2, "<4h")]
)
def test_trace_window_and_binary(scope, encoding, width, fmt):
    scope.attach_scenario(load_scenario("examples/scenarios/scope-ch1.json")).resume()
    q = scope.process_command
    q("DATA:START 2")
    q("DATA:STOP 5")
    q(f"DATA:WIDTH {width}")
    q(f"DATA:ENCDG {encoding}")
    assert q("WFMOUTPRE:NR_PT?") == "4"
    assert float(q("WFMP:XIN?")) == pytest.approx(0.01 / 8)
    gain = float(q("WFMOUTPRE:YMULT?"))
    scope.queue_command_response("CURVE?")
    block = scope.read_output()
    assert block.startswith(f"#1{4 * width}".encode())
    codes = struct.unpack(fmt, block[3:-1])
    assert [v * gain for v in codes] == pytest.approx([1, 0, -1, 0])
    q("DAT:ENC ASC")
    assert float(q("CURV?").split(",")[0]) * gain == pytest.approx(0.5, abs=0.021)
    assert q("SYST:ERR?").startswith("0,")


def test_bus_and_opc(scope):
    q = scope.process_command
    q("*ESE 1;*SRE 32;TRIG:SOUR BUS;ACQ:STATE 1;*OPC")
    assert q("TRIG:STATE?") == "READY"
    assert int(q("*STB?")) == 0
    q("*TRG")
    assert q("*OPC?") == "1"
    assert int(q("*STB?")) & 96 == 96
    assert q("*ESR?") == "1"
    assert q("ACQ:STATE?") == "0"


def test_edge_and_force(scope):
    q = scope.process_command
    q("TRIG:A:MOD NORM;TRIG:A:LEV 2;ACQ:STATE RUN")
    assert q("TRIG:STATE?") == "READY"
    q("TRIG:FORC")
    assert q("*OPC?") == "1"
    q("TRIG:A:LEV 0;ACQ:STATE RUN")
    assert q("TRIG:STATE?") != "READY"
    assert q("*OPC?") == "1"
    assert q("ACQ:NUMAC?") == "2"


def test_binary_over_tcp(scope):
    server = SCPIServer(scope, SimpleNamespace(web_dashboard=None), host="127.0.0.1", port=0)
    assert server.start()
    try:
        with socket.create_connection((server.host, server.port), timeout=3) as client:
            with client.makefile("rb") as reader:
                client.sendall(b"DATA:ENC RIB;DATA:WIDTH 2;DATA:STOP 100;CURVE?\n")
                assert reader.read(5) == b"#3200"
                assert len(reader.read(200)) == 200
                assert reader.read(1) == b"\n"
                client.sendall(b"SYST:ERR?\n")
                assert reader.readline().startswith(b"0,")
    finally:
        server.stop()


def test_invalid_window_does_not_advance(scope):
    scope.attach_scenario(load_scenario("examples/scenarios/scope-ch1.json")).resume()
    q = scope.process_command
    q("DAT:STOP 9")
    assert q("CURV?") == ""
    assert q("SYST:ERR?").startswith("-222,")
    q("DAT:STOP 4")
    assert q("CURV?") == "0,25,0,-25"


def test_stop_and_external(scope):
    q = scope.process_command
    q("ACQ:STOPA SEQ;TRIG:SOUR EXT;ACQ:STATE RUN")
    assert q("ACQ:STATE?") == "1"
    assert scope.external_trigger() == 1
    assert q("*OPC?") == "1"
    q("ACQ:STATE RUN;ACQ:STATE 0")
    assert q("ACQ:STATE?") == "0"
    assert q("SYST:ERR?").startswith("0,")


@pytest.mark.parametrize("policy", ["read", "trigger", "operation"])
def test_capture_freezes_all_inputs_and_scaling(scope, policy):
    data = Path("examples/scenarios/scope-ch1.json").read_text()
    player = scope.attach_scenario(loads_scenario(data.replace('"read"', f'"{policy}"')))
    player.resume()
    q = scope.process_command
    q("ACQ:STATE RUN")
    assert q("*OPC?") == "1"
    q("*CLS;CH1:SCA 2;HOR:SCA 0.002;CH2:COUP GND")
    for _ in range(2):
        assert q("CURV?") == "0,25,0,-25,0,25,0,-25"
        assert float(q("MEAS:RMS? CH1")) == pytest.approx(2**-0.5)
        assert float(q("MEAS:RMS? CH2")) == pytest.approx(2**-0.5)
        assert float(q("MEAS:FREQ? CH1")) == pytest.approx(200)
        assert float(q("WFMP:XIN?")) == pytest.approx(0.01 / 8)
        assert float(q("WFMP:YMULT?")) == pytest.approx(0.04)
    assert player.position("CH1").reads == 1
    q("ACQ:STATE RUN")
    assert q("*OPC?") == "1"
    assert float(q("MEAS:MAXI? CH1")) == 0.5
    assert float(q("MEAS:RMS? CH2")) == 0
    assert float(q("WFMP:YMULT?")) == pytest.approx(0.08)
    assert float(q("WFMP:XIN?")) == pytest.approx(0.02 / 8)
    assert player.position("CH1").reads == 2
    q("*RST")
    assert float(q("MEAS:MAXI? CH1")) == 1
    assert q("SYST:ERR?").startswith("0,")


def test_failed_capture_preserves_last_good_record_and_releases_opc(scope):
    data = Path("examples/scenarios/scope-ch1.json").read_text()
    scope.attach_scenario(loads_scenario(data.replace("hold-last", "error"))).resume()
    q = scope.process_command
    for _ in range(3):
        q("ACQ:STATE RUN")
        assert q("*OPC?") == "1"
    assert q("ACQ:NUMAC?") == "2"
    assert q("SYST:ERR?").startswith("-230,")
    assert float(q("MEAS:MAXI?")) == 0.5
    scope.attach_scenario(load_scenario("examples/scenarios/scope-ch1.json")).resume()
    assert float(q("MEAS:MAXI?")) == 1


def test_stop_discards_incomplete_record(scope):
    q = scope.process_command
    q("ACQ:STATE RUN")
    assert q("*OPC?") == "1"
    scope.acquisition.auto_progress = False
    q("CH1:COUP GND;ACQ:STATE RUN")
    assert q("ACQ:STATE?") == "1"
    q("ACQ:STATE STOP")
    assert q("ACQ:NUMAC?") == "1"
    assert float(q("MEAS:RMS?")) == pytest.approx(2**-0.5)


def test_continuous_edges_recheck_live_input_and_keep_last_record(scope):
    player = scope.attach_scenario(load_scenario("examples/scenarios/scope-ch1.json"))
    player.resume()
    q = scope.process_command
    q("TRIG:A:MOD NORM;TRIG:A:LEV 0.75;ACQ:STOPA RUNST;ACQ:STATE RUN")
    try:
        deadline = time.monotonic() + 2
        while q("TRIG:STATE?") != "READY" and time.monotonic() < deadline:
            time.sleep(0.005)
        assert q("TRIG:STATE?") == "READY"
        assert q("ACQ:NUMAC?") == "1"
        assert float(q("MEAS:MAXI?")) == 1
        assert player.position("CH1").reads == 1
        q("ACQ:STOPA SEQ;TRIG:A:LEV 0.25")
        deadline = time.monotonic() + 2
        while q("ACQ:STATE?") == "1" and time.monotonic() < deadline:
            time.sleep(0.005)
        assert q("ACQ:NUMAC?") == "2"
        assert float(q("MEAS:MAXI?")) == 0.5
    finally:
        q("ACQ:STATE STOP")
    assert q("SYST:ERR?").startswith("0,")
