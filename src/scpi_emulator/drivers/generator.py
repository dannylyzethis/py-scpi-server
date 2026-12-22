"""Catalog entry for the single-output signal generator."""

from scpi_emulator import EMULATOR_FIRMWARE, __version__

from .catalog import (
    CatalogError,
    DriverDescriptor,
    DriverMaturity,
    InstrumentRequest,
    ModelDescriptor,
    SupportLevel,
    TransportDescriptor,
)


class GeneratorDriver:
    descriptor = DriverDescriptor(
        id="virtual-generator",
        display_name="Virtual Signal Generator",
        version=__version__,
        maturity=DriverMaturity.EXPERIMENTAL,
        models=(
            ModelDescriptor(
                model="generator-1-output",
                display_name="Virtual Signal Generator 1 Output",
                instrument_class="Signal Generator",
                firmware_snapshots=(EMULATOR_FIRMWARE,),
            ),
        ),
        transports=(
            TransportDescriptor(
                "raw-socket", "TCPIP::{host}::{port}::SOCKET", SupportLevel.IMPLEMENTED
            ),
        ),
        scenario_inputs=(),
        command_coverage=(),
    )

    def create_instrument(self, request: InstrumentRequest) -> object:
        from scpi_emulator.instrument import SCPIInstrument

        model = self.descriptor.model(request.model)
        if (
            request.configuration
            or request.firmware
            and request.firmware not in model.firmware_snapshots
        ):
            raise CatalogError("Unsupported generator configuration or firmware")
        instrument = SCPIInstrument(
            request.name or model.display_name,
            request.instrument_id,
            serial_number=request.serial_number,
            signal_generator=True,
        )
        instrument.set_reported_model(request.reported_model or model.display_name)
        return instrument
