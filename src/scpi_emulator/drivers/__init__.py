"""Instrument driver catalog and built-in driver families."""

from pathlib import Path

from .catalog import (
    DRIVER_ENTRY_POINT_GROUP,
    CatalogError,
    CommandCoverage,
    ConfigurationFieldDescriptor,
    ConfigurationFieldType,
    DriverCatalog,
    DriverDescriptor,
    DriverMaturity,
    InstrumentDriver,
    InstrumentRequest,
    ModelDescriptor,
    ModelMatch,
    ScenarioInputDescriptor,
    SupportLevel,
    TransportDescriptor,
)
from .csv_driver import CSV_DRIVER_ID, CSVDriver
from .dmm import DMM_DRIVER_ID, DMMDriver
from .generator import GeneratorDriver
from .power_supply import POWER_SUPPLY_DRIVER_ID, PowerSupplyDriver
from .scope import SCOPE_DRIVER_ID, ScopeDriver
from .vna import VNA_DRIVER_ID, VNADriver


def build_driver_catalog(
    *, discover_plugins: bool = True, csv_directory: str | Path | None = None
) -> DriverCatalog:
    """Create a fresh catalog containing built-ins and optional entry-point drivers."""
    catalog = DriverCatalog(
        (DMMDriver(), VNADriver(), PowerSupplyDriver(), ScopeDriver(), GeneratorDriver())
    )
    if csv_directory is not None:
        catalog.register(CSVDriver(csv_directory))
    if discover_plugins:
        catalog.discover()
    return catalog


__all__ = [
    "DRIVER_ENTRY_POINT_GROUP",
    "CSV_DRIVER_ID",
    "DMM_DRIVER_ID",
    "VNA_DRIVER_ID",
    "POWER_SUPPLY_DRIVER_ID",
    "SCOPE_DRIVER_ID",
    "ScopeDriver",
    "GeneratorDriver",
    "CatalogError",
    "CommandCoverage",
    "ConfigurationFieldDescriptor",
    "ConfigurationFieldType",
    "CSVDriver",
    "DriverCatalog",
    "DriverDescriptor",
    "DriverMaturity",
    "DMMDriver",
    "InstrumentDriver",
    "InstrumentRequest",
    "ModelDescriptor",
    "ModelMatch",
    "VNADriver",
    "PowerSupplyDriver",
    "ScenarioInputDescriptor",
    "SupportLevel",
    "TransportDescriptor",
    "build_driver_catalog",
]
