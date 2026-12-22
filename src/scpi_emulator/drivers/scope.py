"""Generic oscilloscope profiles."""

from scpi_emulator import EMULATOR_FIRMWARE, __version__

from .catalog import (
    CatalogError,
    ConfigurationFieldDescriptor,
    ConfigurationFieldType,
    DriverDescriptor,
    DriverMaturity,
    InstrumentRequest,
    ModelDescriptor,
    ScenarioInputDescriptor,
    SupportLevel,
    TransportDescriptor,
)

SCOPE_DRIVER_ID = "virtual-scope"
PROFILES = {
    f"scope-{family.lower()}-{count}-channel": (family, count)
    for family in ("A", "B")
    for count in (2, 4)
}


class ScopeDriver:
    descriptor = DriverDescriptor(
        id=SCOPE_DRIVER_ID,
        display_name="Virtual Oscilloscope",
        version=__version__,
        maturity=DriverMaturity.EXPERIMENTAL,
        models=tuple(
            ModelDescriptor(
                model=key,
                display_name=f"Virtual Oscilloscope Type {family} {count} Channel",
                instrument_class="Oscilloscope",
                firmware_snapshots=(EMULATOR_FIRMWARE,),
                configuration_fields=(
                    ConfigurationFieldDescriptor(
                        "bandwidth_hz",
                        ConfigurationFieldType.INTEGER,
                        "Reported analog bandwidth in Hz. No analog filtering is simulated.",
                        default=100_000_000,
                        minimum=1,
                    ),
                    *(
                        ConfigurationFieldDescriptor(
                            f"ch{i}_source",
                            ConfigurationFieldType.STRING,
                            f"Bench signal generator ID connected to CH{i}.",
                        )
                        for i in range(1, count + 1)
                    ),
                ),
            )
            for key, (family, count) in PROFILES.items()
        ),
        transports=(
            TransportDescriptor(
                "raw-socket", "TCPIP::{host}::{port}::SOCKET", SupportLevel.IMPLEMENTED
            ),
            TransportDescriptor("vxi-11", "TCPIP::{host}::inst0::INSTR", SupportLevel.IMPLEMENTED),
            TransportDescriptor(
                "hislip", "TCPIP::{host}::hislip0,{port}::INSTR", SupportLevel.IMPLEMENTED
            ),
        ),
        scenario_inputs=(
            ScenarioInputDescriptor(
                "trace",
                SupportLevel.IMPLEMENTED,
                "Real voltage vectors named CH1 through CH4, one per available input.",
            ),
        ),
        command_coverage=(),
    )

    def create_instrument(self, request: InstrumentRequest) -> object:
        from scpi_emulator.instrument import SCPIInstrument

        model = self.descriptor.model(request.model)
        if request.firmware and request.firmware not in model.firmware_snapshots:
            raise CatalogError("Unsupported scope firmware")
        if set(request.configuration) - {field.name for field in model.configuration_fields}:
            raise CatalogError("Unknown scope configuration field")
        bandwidth = request.configuration.get("bandwidth_hz", model.configuration_fields[0].default)
        if type(bandwidth) is not int or bandwidth < 1:
            raise CatalogError("bandwidth_hz must be a positive integer")
        family, count = PROFILES[model.model]
        instrument = SCPIInstrument(
            request.name or model.display_name,
            request.instrument_id,
            serial_number=request.serial_number,
            scope_channels=count,
            scope_family=family,
            scope_bandwidth=bandwidth,
        )
        instrument.set_reported_model(request.reported_model or model.display_name)
        return instrument
