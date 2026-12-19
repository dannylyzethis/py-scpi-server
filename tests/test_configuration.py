import csv
from pathlib import Path

import pytest

from scpi_emulator.configuration import (
    ConfigurationError,
    ExcelReader,
    load_compatibility_instruments,
)
from scpi_emulator.runtime import SCPIEmulatorManager
from scpi_emulator.scenario import (
    AdvancePolicy,
    EndPolicy,
    ScenarioDefinition,
    ScenarioSample,
    ScenarioStream,
    StreamKind,
)

REPOSITORY_ROOT = Path(__file__).parents[1]
CSV_EXAMPLES = REPOSITORY_ROOT / "examples" / "csv"
SHIPPED_CATALOGS = (
    (CSV_EXAMPLES / "basic" / "scpi_instruments_example.csv", 2),
    (CSV_EXAMPLES / "catalog" / "detailed_instruments.csv", 9),
    (CSV_EXAMPLES / "mixed" / "mixed-bench.csv", 1),
    (CSV_EXAMPLES / "vna" / "vna-commands.csv", 1),
)


def test_csv_configuration_loads_multiple_instruments(tmp_path: Path) -> None:
    config = tmp_path / "instruments.csv"
    config.write_text(
        "Equipment,Port,Command,Response,Validation\n"
        'DMM,6101,*IDN?,"Vendor,DMM,SN1,1.0",\n'
        ',,VOLT (.+),OK,"range:0,10"\n'
        ",,VOLT?,5,\n"
        "PSU,6102,OUTP (.+),OK,bool\n"
        ",,OUTP?,OFF,\n",
        encoding="utf-8",
    )

    manager = SCPIEmulatorManager()
    assert manager.load_from_file(config)

    assert set(manager.instruments) == {"dmm", "psu"}
    assert manager.instruments["dmm"]["port"] == 6101
    assert manager.instruments["psu"]["port"] == 6102

    dmm = manager.instruments["dmm"]["instrument"]
    assert dmm.process_command("*IDN?") == "Vendor,DMM,SN1,1.0"
    assert "*IDN?" not in dmm.csv_compatibility.commands
    assert "VOLT (.+)" in dmm.csv_compatibility.commands
    assert dmm.process_command("VOLT 6") == "OK"
    assert dmm.process_command("VOLT?") == "6"


def test_typed_common_commands_cannot_be_replaced_by_csv_rows(tmp_path: Path) -> None:
    config = tmp_path / "common_commands.csv"
    config.write_text(
        "Equipment,Port,Command,Response,Validation\n"
        'Device,6101,*IDN?,"CSV,Device,SN,9.9",\n'
        ",,*RST,NOT-A-RESET,\n"
        ',,*TST?,"not zero",\n'
        ",,SYST:VERS?,1234,\n"
        ',,VOLT (.+),OK,"range:0,10"\n'
        ",,VOLT?,5,\n",
        encoding="utf-8",
    )

    manager = SCPIEmulatorManager()
    assert manager.load_from_file(config)
    instrument = manager.instruments["device"]["instrument"]

    assert instrument.process_command("*IDN?") == "CSV,Device,SN,9.9"
    assert instrument.process_command("VOLT 7") == "OK"
    assert instrument.process_command("*RST") == ""
    assert instrument.process_command("VOLT?") == "5"
    assert instrument.process_command("*TST?") == "0"
    assert instrument.process_command("SYST:VERS?") == "1999.0"
    assert {"*IDN?", "*RST", "*TST?", "SYST:VERS?"}.isdisjoint(
        instrument.csv_compatibility.commands
    )


def test_configuration_rejects_missing_required_columns(tmp_path: Path) -> None:
    config = tmp_path / "invalid.csv"
    config.write_text("Equipment,Port,Command\nDMM,6101,*IDN?\n", encoding="utf-8")

    manager = SCPIEmulatorManager()
    assert manager.load_from_file(config) is False
    assert manager.instruments == {}


@pytest.mark.parametrize(
    ("path", "instrument_count"),
    SHIPPED_CATALOGS,
)
def test_shipped_catalogs_are_canonical_and_loadable(path: Path, instrument_count: int) -> None:
    with path.open(encoding="utf-8-sig", newline="") as source:
        rows = list(csv.reader(source))

    assert rows[0] == ["Equipment", "Port", "Command", "Response", "Validation"]
    assert {len(row) for row in rows} == {5}

    manager = SCPIEmulatorManager()
    assert manager.load_from_file(path)
    assert len(manager.instruments) == instrument_count
    assert "```" not in manager.instruments


@pytest.mark.parametrize(("path", "instrument_count"), SHIPPED_CATALOGS)
def test_shipped_example_directories_are_directly_loadable(
    path: Path, instrument_count: int
) -> None:
    manager = SCPIEmulatorManager()
    assert manager.load_from_file(path.parent)
    assert len(manager.instruments) == instrument_count


def test_supported_examples_and_container_use_the_organized_layout() -> None:
    assert not list(REPOSITORY_ROOT.glob("*.csv"))
    assert not (REPOSITORY_ROOT / "legacy").exists()
    assert not (REPOSITORY_ROOT / "test-server.py").exists()

    dockerfile = (REPOSITORY_ROOT / "Dockerfile").read_text(encoding="utf-8")
    example = "examples/csv/basic/scpi_instruments_example.csv"
    assert f"COPY {example} ./examples/csv/basic/" in dockerfile
    assert f'CMD ["--load", "{example}"' in dockerfile


def test_vna_identity_response_is_not_truncated() -> None:
    manager = SCPIEmulatorManager()
    assert manager.load_from_file(CSV_EXAMPLES / "vna" / "vna-commands.csv")

    vna = manager.instruments["virtual_vna_2_port_csv_static"]["instrument"]
    assert vna.process_command("*IDN?") == ("SCPI Emulator,Virtual VNA 2 Port,EMU00000001,E.1.0")
    assert vna.process_command("SYST:CAP:FREQ:MAX?") == "50000000000"
    assert vna.process_command("SENS1:FREQ:STOP?") == "50000000000"
    assert vna.process_command("SENS1:FREQ:STOP 51e9") == ""
    assert vna.process_command("SYST:ERR?").startswith('-222,"Data out of range')
    # Typed VNA data owns this command now; validate sweep shape instead of the old canned row.
    formatted = vna.process_command("CALC1:DATA? FDAT").split(",")
    assert len(formatted) == 201
    assert set(formatted) == {"-inf"}


@pytest.mark.parametrize(
    ("rows", "message"),
    [
        (
            [
                "Device,6101,*IDN?,Device A,",
                "Other Device,6101,*IDN?,Device B,",
            ],
            "duplicate port 6101",
        ),
        (
            [
                "My Device,6101,*IDN?,Device A,",
                "My-Device,6102,*IDN?,Device B,",
            ],
            "duplicate equipment identifier 'my_device'",
        ),
        (
            [
                "Device,6101,*IDN?,Device A,",
                ",,*IDN?,Device B,",
            ],
            "duplicate command '*IDN?'",
        ),
        (
            ["Device,6101,VOLT (.+),OK,custom:1"],
            "unsupported validation rule 'custom:1'",
        ),
    ],
)
def test_semantically_invalid_configuration_is_rejected(
    tmp_path: Path, caplog, rows: list[str], message: str
) -> None:
    config = tmp_path / "invalid.csv"
    config.write_text(
        "Equipment,Port,Command,Response,Validation\n" + "\n".join(rows) + "\n",
        encoding="utf-8",
    )

    manager = SCPIEmulatorManager()
    assert manager.load_from_file(config) is False
    assert message in caplog.text


def test_spilled_csv_fields_are_rejected_with_actionable_error(tmp_path: Path, caplog) -> None:
    config = tmp_path / "spilled.csv"
    config.write_text(
        "Equipment,Port,Command,Response,Validation\n"
        "Device,6101,*IDN?,Vendor,Model,Serial,Firmware\n",
        encoding="utf-8",
    )

    manager = SCPIEmulatorManager()
    assert manager.load_from_file(config) is False
    assert "quote values containing commas" in caplog.text


def test_failed_reload_preserves_active_configuration(tmp_path: Path) -> None:
    manager = SCPIEmulatorManager()
    assert manager.load_from_file(CSV_EXAMPLES / "basic" / "scpi_instruments_example.csv")
    original_ids = set(manager.instruments)

    invalid = tmp_path / "invalid.csv"
    invalid.write_text(
        "Equipment,Port,Command,Response,Validation\nDevice,not-a-port,*IDN?,Device,\n",
        encoding="utf-8",
    )

    assert manager.load_from_file(invalid) is False
    assert set(manager.instruments) == original_ids


def test_command_with_empty_response_is_loaded(tmp_path: Path) -> None:
    config = tmp_path / "write_only.csv"
    config.write_text(
        "Equipment,Port,Command,Response,Validation\nDevice,6101,ACTION,,\n",
        encoding="utf-8",
    )

    manager = SCPIEmulatorManager()
    assert manager.load_from_file(config)
    assert manager.instruments["device"]["instrument"].process_command("ACTION") == ""


def test_csv_response_marker_reads_and_advances_attached_scenario(tmp_path: Path) -> None:
    config = tmp_path / "scenario.csv"
    config.write_text(
        "Equipment,Port,Command,Response,Validation\n"
        "Queue Reader,6101,VALUE?,{{scenario:dut.value}},\n"
        ",,NEXT (.+),{{scenario:dut.value}},\n"
        ",,STATUS?,READY,\n",
        encoding="utf-8",
    )
    manager = SCPIEmulatorManager()
    assert manager.load_from_file(config)
    instrument = manager.instruments["queue_reader"]["instrument"]

    assert instrument.process_command("VALUE?") == "0"
    assert instrument.process_command("NEXT ignored") == "0"
    assert instrument.process_command("STATUS?") == "READY"

    instrument.attach_scenario(
        ScenarioDefinition(
            "csv-values",
            (
                ScenarioStream(
                    "dut.value",
                    StreamKind.SCALAR,
                    (ScenarioSample(1.25), ScenarioSample(2.5)),
                    advance=AdvancePolicy.READ,
                    end=EndPolicy.HOLD_LAST,
                ),
            ),
        )
    )

    assert instrument.process_command("VALUE?") == "1.25"
    assert instrument.process_command("NEXT ignored") == "2.5"
    assert instrument.process_command("VALUE?") == "2.5"
    assert instrument.process_command("STATUS?") == "READY"


def test_comma_csv_with_semicolons_is_not_sniffed_as_semicolon_delimited(tmp_path: Path) -> None:
    config = tmp_path / "semicolons.csv"
    config.write_text(
        'Equipment,Port,Command,Response,Validation\nMeter,5025,DATA?,;"a";b;c;d,\n',
        encoding="utf-8",
    )

    rows = ExcelReader.read_csv(config)

    assert rows == [
        {
            "Equipment": "Meter",
            "Port": "5025",
            "Command": "DATA?",
            "Response": ';"a";b;c;d',
            "Validation": "",
        }
    ]


def test_semicolon_delimited_csv_still_loads(tmp_path: Path) -> None:
    config = tmp_path / "european.csv"
    config.write_text(
        "Equipment;Port;Command;Response;Validation\nMeter;5025;DATA?;1,25;range:0,10\n",
        encoding="utf-8",
    )

    rows = ExcelReader.read_csv(config)

    assert rows[0]["Response"] == "1,25"
    assert rows[0]["Validation"] == "range:0,10"


def test_identification_rejects_extra_commas(tmp_path: Path) -> None:
    config = tmp_path / "identity.csv"
    config.write_text(
        "Equipment,Port,Command,Response,Validation\n"
        'Meter,5025,*IDN?,"Vendor,Model,Serial,Firm,Extra",\n',
        encoding="utf-8",
    )
    with pytest.raises(ConfigurationError, match="exactly four"):
        load_compatibility_instruments(config)
