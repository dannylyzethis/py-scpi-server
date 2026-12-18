import json

from scpi_emulator.instrument import SCPIInstrument


def vna(tmp_path, instrument_id="vna-2-port"):
    return SCPIInstrument("Virtual VNA 2 Port", instrument_id, state_directory=tmp_path)


def test_named_state_file_round_trip_persists_composition_and_power(tmp_path):
    instrument = vna(tmp_path)
    instrument.process_command('CALC2:PAR:DEF:EXT "Gain","S21"')
    instrument.process_command('DISP:WIND2:TRAC3:FEED "Gain"')
    instrument.process_command("SENS2:FREQ:STAR 2GHz")
    instrument.process_command("SOUR2:POW1 -17.5")
    instrument.process_command("SOUR2:POW:STAR -25")
    instrument.process_command("SOUR2:POW:STOP -5")
    instrument.process_command("SENS2:GCOM:POW:STAR -35")
    instrument.process_command("SENS2:GCOM:POW:STOP 5")
    instrument.process_command("SENS2:GCOM:COMP:POW -3.5")
    instrument.process_command('MMEM:STOR:STAT "bench.sta"')

    saved = json.loads((tmp_path / "vna-2-port" / "bench.sta").read_text())
    assert set(saved) == {
        "schema_version",
        "channels",
        "windows",
        "power",
        "compression_power",
    }
    assert saved["schema_version"] == 2
    assert "frequency" not in json.dumps(saved).lower()
    assert instrument.process_command("MMEM:CAT?") == '"bench.sta"'

    instrument.process_command("*RST")
    assert instrument.process_command("CALC2:PAR:CAT?") == ""
    instrument.process_command('MMEM:LOAD:STAT "bench.sta"')
    assert instrument.process_command("CALC2:PAR:CAT?") == '"Gain,S21"'
    assert instrument.process_command("DISP:WIND2:TRAC3:FEED?") == "Gain"
    assert instrument.process_command("SENS2:FREQ:STAR?") == "10000000"
    assert instrument.process_command("SOUR2:POW1?") == "-17.5"
    assert instrument.process_command("SOUR2:POW:STAR?") == "-25.0"
    assert instrument.process_command("SOUR2:POW:STOP?") == "-5.0"
    assert instrument.process_command("SENS2:GCOM:POW:STAR?") == "-35.0"
    assert instrument.process_command("SENS2:GCOM:POW:STOP?") == "5.0"
    assert instrument.process_command("SENS2:GCOM:COMP:POW?") == "-3.5"


def test_version_two_recall_preserves_live_non_power_settings(tmp_path):
    instrument = vna(tmp_path)
    instrument.process_command('CALC2:PAR:DEF:EXT "Gain","S21"')
    instrument.process_command("SOUR2:POW1 -17.5")
    instrument.process_command("SOUR2:POW:STAR -25")
    instrument.process_command("SOUR2:POW:STOP -5")
    instrument.process_command("SENS2:GCOM:POW:STAR -35")
    instrument.process_command("SENS2:GCOM:POW:STOP 5")
    instrument.process_command("SENS2:GCOM:COMP:POW -3.5")
    instrument.process_command('MMEM:STOR:STAT "live.sta"')

    instrument.process_command("SENS:FREQ:STAR 1.5GHz")
    instrument.process_command("SENS:FREQ:STOP 6GHz")
    instrument.process_command("SENS:SWE:POIN 11")
    instrument.process_command("SENS:BAND 5kHz")
    instrument.process_command("SENS2:FREQ:STAR 2.2GHz")
    instrument.process_command("SENS2:FREQ:STOP 8.5GHz")
    instrument.process_command("SENS2:SWE:POIN 401")
    instrument.process_command("SENS2:BAND 10kHz")
    instrument.process_command("SENS2:SWE:DWEL 0.002S")
    instrument.process_command("SENS2:SEGM1:ADD")
    instrument.process_command("SENS2:SEGM2:ADD")
    instrument.process_command("SENS2:SEGM1:FREQ:STAR 3GHz")
    instrument.process_command("SENS2:SEGM1:FREQ:STOP 4GHz")
    instrument.process_command("SENS2:SEGM1:SWE:POIN 51")
    instrument.process_command("SENS2:SEGM1:BWID 2.5kHz")
    instrument.process_command("SENS2:SEGM2:FREQ:STAR 6GHz")
    instrument.process_command("SENS2:SEGM2:FREQ:STOP 7GHz")
    instrument.process_command("SENS2:SEGM2:SWE:POIN 17")
    instrument.process_command("SENS2:SEGM2:BWID 5kHz")
    instrument.process_command("SENS2:SWE:TYPE SEGM")
    instrument.process_command("SENS2:GCOM:STAT ON")
    instrument.process_command("SENS2:GCOM:COMP:STAT ON")
    instrument.process_command("SENS2:GCOM:SWE:POIN 21")
    instrument.process_command("SENS2:GCOM:COMP:DB 2.5")
    instrument.process_command("SENS2:GCOM:COMP:REF EXT")
    instrument.process_command("SENS2:GCS:COMP:ALG BACK")
    instrument.process_command("SENS2:GCS:COMP:BACK:LEV 8")
    instrument.process_command("SENS2:GCS:SWE:FREQ:POIN 101")
    instrument.process_command('SENS2:GCS:SAFE:DC:PAR "bias"')
    instrument.process_command("SOUR:POW:STAR -4")
    instrument.process_command("SOUR2:POW1 -1")
    instrument.process_command("SOUR2:POW:STAR -2")
    instrument.process_command("SOUR2:POW:STOP 1")
    instrument.process_command("SENS2:GCOM:POW:STAR -40")
    instrument.process_command("SENS2:GCOM:POW:STOP 10")
    instrument.process_command("SENS2:GCOM:COMP:POW -8")

    assert instrument.process_command('MMEM:LOAD:STAT "live.sta"') == ""

    assert instrument.process_command("SENS:FREQ:STAR?") == "1500000000"
    assert instrument.process_command("SENS:FREQ:STOP?") == "6000000000"
    assert instrument.process_command("SENS:SWE:POIN?") == "11"
    assert instrument.process_command("SENS:BAND?") == "5000.0"
    assert instrument.process_command("SENS2:FREQ:STAR?") == "2200000000"
    assert instrument.process_command("SENS2:FREQ:STOP?") == "8500000000"
    assert instrument.process_command("SENS2:SWE:POIN?") == "401"
    assert instrument.process_command("SENS2:BAND?") == "10000.0"
    assert instrument.process_command("SENS2:SWE:DWEL?") == "0.002"
    assert instrument.process_command("SENS2:SWE:TYPE?") == "SEGMent"
    assert instrument.process_command("SENS2:SEGM:COUN?") == "2"
    assert instrument.process_command("SENS2:SEGM1:FREQ:STAR?") == "3000000000"
    assert instrument.process_command("SENS2:SEGM1:FREQ:STOP?") == "4000000000"
    assert instrument.process_command("SENS2:SEGM1:SWE:POIN?") == "51"
    assert instrument.process_command("SENS2:SEGM1:BWID?") == "2500"
    assert instrument.process_command("SENS2:SEGM2:FREQ:STAR?") == "6000000000"
    assert instrument.process_command("SENS2:SEGM2:FREQ:STOP?") == "7000000000"
    assert instrument.process_command("SENS2:SEGM2:SWE:POIN?") == "17"
    assert instrument.process_command("SENS2:SEGM2:BWID?") == "5000"
    assert instrument.process_command("SENS2:GCOM:STAT?") == "1"
    assert instrument.process_command("SENS2:GCOM:COMP:STAT?") == "1"
    assert instrument.process_command("SENS2:GCOM:SWE:POIN?") == "21"
    assert instrument.process_command("SENS2:GCOM:COMP:DB?") == "2.5"
    assert instrument.process_command("SENS2:GCOM:COMP:REF?") == "EXTernal"
    assert instrument.process_command("SENS2:GCS:COMP:ALG?") == "BACKoff"
    assert instrument.process_command("SENS2:GCS:COMP:BACK:LEV?") == "8"
    assert instrument.process_command("SENS2:GCS:SWE:FREQ:POIN?") == "101"
    assert instrument.process_command("SENS2:GCS:SAFE:DC:PAR?") == "bias"
    assert instrument.process_command("SOUR:POW:STAR?") == "-10.0"
    assert instrument.process_command("SOUR2:POW1?") == "-17.5"
    assert instrument.process_command("SOUR2:POW:STAR?") == "-25.0"
    assert instrument.process_command("SOUR2:POW:STOP?") == "-5.0"
    assert instrument.process_command("SENS2:GCOM:POW:STAR?") == "-35.0"
    assert instrument.process_command("SENS2:GCOM:POW:STOP?") == "5.0"
    assert instrument.process_command("SENS2:GCOM:COMP:POW?") == "-3.5"


def test_version_one_state_files_remain_loadable_and_leave_power_unchanged(tmp_path):
    instrument = vna(tmp_path)
    directory = tmp_path / "vna-2-port"
    directory.mkdir(parents=True)
    payload = {
        "schema_version": 1,
        "channels": [{"number": 2, "measurements": [{"name": "Gain", "parameter": "S21"}]}],
        "windows": [],
    }
    (directory / "legacy.sta").write_text(json.dumps(payload), encoding="utf-8")
    instrument.process_command('CALC2:PAR:DEF:EXT "Before","S11"')
    instrument.process_command("SOUR2:POW1 -12")

    instrument.process_command('MMEM:LOAD:STAT "legacy.sta"')

    assert instrument.process_command("CALC2:PAR:CAT?") == '"Gain,S21"'
    assert instrument.process_command("SOUR2:POW1?") == "-12.0"


def test_catalog_delete_and_instrument_isolation(tmp_path):
    first = vna(tmp_path, "one")
    second = vna(tmp_path, "two")
    first.process_command('MMEM:STOR:STAT "z.sta"')
    first.process_command('MMEM:STOR:STAT "a.sta"')

    assert first.process_command("MMEM:CAT?") == '"a.sta,z.sta"'
    assert second.process_command("MMEM:CAT?") == "EMPTY"
    assert first.process_command('MMEM:DEL "a.sta"') == ""
    assert first.process_command("MMEM:CAT?") == '"z.sta"'


def test_missing_unsafe_and_malformed_files_report_errors_without_mutation(tmp_path):
    instrument = vna(tmp_path)
    original = instrument.process_command("CALC:PAR:CAT?")

    for command, code in (
        ('MMEM:LOAD:STAT "missing.sta"', "-256"),
        ('MMEM:STOR:STAT "../escape.sta"', "-257"),
        ('MMEM:DEL "missing.sta"', "-256"),
    ):
        assert instrument.process_command(command) == ""
        assert instrument.process_command("SYST:ERR?").startswith(code)

    directory = tmp_path / "vna-2-port"
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "bad.sta").write_text('{"schema_version": 1}', encoding="utf-8")
    assert instrument.process_command('MMEM:LOAD:STAT "bad.sta"') == ""
    assert instrument.process_command("SYST:ERR?").startswith("-257")
    assert instrument.process_command("CALC:PAR:CAT?") == original


def test_recall_rejects_dangling_trace_atomically(tmp_path):
    instrument = vna(tmp_path)
    directory = tmp_path / "vna-2-port"
    directory.mkdir(parents=True)
    payload = {
        "schema_version": 1,
        "channels": [{"number": 2, "measurements": []}],
        "windows": [{"number": 2, "traces": [{"number": 1, "measurement": "missing"}]}],
    }
    (directory / "dangling.sta").write_text(json.dumps(payload), encoding="utf-8")

    instrument.process_command('MMEM:LOAD:STAT "dangling.sta"')
    assert instrument.process_command("SYST:ERR?").startswith("-257")
    assert instrument.process_command("CALC:PAR:CAT?") == '"CH1_S11_1,S11"'


def test_addressed_objects_are_gated_before_handlers(tmp_path):
    instrument = vna(tmp_path)

    assert instrument.process_command("CALC9:PAR:CAT?") == ""
    assert instrument.process_command("SYST:ERR?").startswith(
        '-200,"Execution error; addressed object does not exist'
    )
    assert instrument.process_command("DISP:WIND9:TRAC2:FEED?") == ""
    assert instrument.process_command("SYST:ERR?").startswith(
        '-200,"Execution error; addressed object does not exist'
    )

    # Commands whose purpose is to create an address remain available.
    assert instrument.process_command('CALC9:PAR:DEF:EXT "New","S21"') == ""
    assert instrument.process_command('DISP:WIND9:TRAC2:FEED "New"') == ""
    assert instrument.process_command("DISP:WIND9:TRAC2:FEED?") == "New"
