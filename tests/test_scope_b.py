import csv
import socket
import struct
from pathlib import Path
from types import SimpleNamespace

import pytest

from scpi_emulator.bench import BenchComposer, load_bench
from scpi_emulator.drivers import InstrumentRequest, ScopeDriver, build_driver_catalog
from scpi_emulator.raw_server import SCPIServer
from scpi_emulator.scenario import load_scenario


@pytest.fixture
def scope_b():
    scope = ScopeDriver().create_instrument(InstrumentRequest("scope2", "scope-b-2-channel"))
    scope.attach_scenario(load_scenario("examples/scenarios/scope-ch1.json")).resume()
    yield scope
    scope.acquisition.abort(1)


def test_bench_and_input_aliases():
    bench = BenchComposer(build_driver_catalog(discover_plugins=False)).compose(
        load_bench("examples/scope-b-bench.json")
    )
    q = bench.instrument("scope2").instrument.process_command
    assert "Type B 4 Channel" in q("*IDN?")
    q("CHANNEL4:SCALE 2;CHANNEL4:DISPLAY OFF;CH4:IMP 50;ACQ:MODE AVER")
    assert q("CH4:SCAL?") == "2.0"
    assert q("SEL:CH4?") == "0"
    assert q("CHAN4:IMP?") == "50"
    assert q("ACQ:MODE?") == "AVERAGE"
    q("WAV:SOUR CHANNEL4")
    assert q("DAT:SOUR?") == "CH4"
    assert q("SYST:ERR?").startswith("0,")
    q("*RST")
    assert q("CH4:IMP?") == "1000000"
    assert q("WAV:SOUR?") == "CHAN1"


def test_legacy_type_b_query_spellings(scope_b):
    path = Path("examples/csv/catalog/detailed_instruments.csv")
    active = False
    queries = []
    with path.open(encoding="utf-8-sig", newline="") as source:
        for row in csv.reader(source):
            if not row:
                continue
            if row[0]:
                active = row[0] == "Virtual Oscilloscope Type B"
            if active and "?" in row[2]:
                queries.append(row[2].replace(" (.+)", " CH1"))
    assert queries
    for query in queries:
        assert scope_b.process_command(query), query
        assert scope_b.process_command("SYST:ERR?").startswith("0,"), query


def test_type_b_capture_and_measurements(scope_b):
    q = scope_b.process_command
    q("TIM:SCAL 0.002;TIM:POS -0.01;TRIG:SWE NORM;TRIG:EDGE:SOUR CHAN1")
    q("TRIG:EDGE:SLOP NEG;TRIG:LEV 2;SING")
    assert q("TRIG:STATE?") == "READY"
    q("TFOR")
    assert q("*OPC?") == "1"
    q("HOR:MAIN:POS 0;WAV:POIN 4")
    assert float(q("WFMP:XOFF?")) == -0.01
    assert float(q("WFMP:YMU?")) == 0.04
    assert float(q("WAV:XINC?")) == 0.0025
    assert q("WAV:DATA?") == "0.0,1.0,0.0,-1.0"
    assert q("MEAS:PK2PK? CH1") == q("MEAS:VPP? CHAN1") == "2.0"
    assert q("MEAS:AMPL? CH1") == "1.0"
    assert float(q("MEAS:VRMS? CHANNEL1")) == pytest.approx(2**-0.5)
    q("RUN")
    assert q("ACQ:STATE?") == "1"
    q("STOP")
    assert q("ACQ:STATE?") == "0"
    assert q("SYST:ERR?").startswith("0,")


def test_type_b_errors_do_not_advance(scope_b):
    q = scope_b.process_command
    q("CHAN3:SCAL 1")
    assert q("SYST:ERR?").startswith("-222,")
    q("WAV:SOUR CHAN3")
    assert q("SYST:ERR?").startswith("-224,")
    q("CH1:IMP 75")
    assert q("SYST:ERR?").startswith("-222,")
    q("WAV:POIN 9")
    assert q("WAV:DATA?") == ""
    assert q("SYST:ERR?").startswith("-222,")
    q("WAV:POIN 2")
    assert q("WAV:DATA?") == "0.0,1.0"
    assert q("WAV:DATA?") == "0.0,0.5"


@pytest.mark.parametrize(
    "encoding,order,fmt",
    [("BYTE", "MSBF", ">4b"), ("WORD", "MSBF", ">4h"), ("WORD", "LSBF", "<4h")],
)
def test_type_b_socket_transfer(scope_b, encoding, order, fmt):
    server = SCPIServer(scope_b, SimpleNamespace(web_dashboard=None), host="127.0.0.1", port=0)
    assert server.start()
    try:
        with socket.create_connection((server.host, server.port), timeout=3) as client:
            with client.makefile("rb") as reader:
                client.sendall(
                    f"WAV:FORM {encoding};WAV:BYT {order};WAV:POIN 4;SING;*OPC?\n".encode()
                )
                assert reader.readline().strip() == b"1"
                client.sendall(b"WAV:PRE?\nWAV:DATA?\nSYST:ERR?\n")
                pre = list(map(float, reader.readline().split(b",")))
                assert len(pre) == 10 and pre[2] == 4
                size = struct.calcsize(fmt)
                assert reader.read(3) == f"#1{size}".encode()
                values = struct.unpack(fmt, reader.read(size))
                assert [v * pre[7] for v in values] == pytest.approx([0, 1, 0, -1])
                assert reader.readline() == b"\n"
                assert reader.readline().startswith(b"0,")
    finally:
        server.stop()
