"""Extraction schemas: PFD equipment/connectivity + HMB streams."""

from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, Field, field_validator


class StreamRef(BaseModel):
    """Stream number: diamond on a PFD line; same id as the HMB column."""

    id: str = Field(description="Number inside the stream diamond, e.g. '203', '13'")


class EquipmentItem(BaseModel):
    """One tagged equipment item from the PFD.

    ``inlet_streams`` / ``outlet_streams`` are diamond numbers on connected
    lines (identify fluid paths first). Design parameters are filled only via
    these → HMB. Empty lists → Cap/Duty/dP/Op–Des stay blank.

    Pair each fluid path inlet→outlet by index. HEX example E-20101:
    inlets [202, 205] with outlets [203, 206] means 202→203 and 205→206.
    """

    tag: str
    name: Optional[str] = None
    kind: Optional[str] = Field(
        None,
        description="Optional kind hint: exchanger, vessel, heater, pump, compressor, package, other",
    )
    parent_package: Optional[str] = None
    redundancy: Optional[str] = Field(None, description="e.g. 2x100%, 3x50%")
    inlet_streams: list[str] = Field(
        default_factory=list,
        description="Stream diamond numbers into the equipment (HMB column keys)",
    )
    outlet_streams: list[str] = Field(
        default_factory=list,
        description="Stream diamond numbers out of the equipment (HMB column keys)",
    )
    duty_inlet_streams: list[str] = Field(
        default_factory=list,
        description="Fluid-path inlet diamonds paired by index with duty_outlet_streams (e.g. 202,205)",
    )
    duty_outlet_streams: list[str] = Field(
        default_factory=list,
        description="Fluid-path outlet diamonds paired by index with duty_inlet_streams (e.g. 203,206)",
    )
    receives_from: list[str] = Field(
        default_factory=list,
        description=(
            "Upstream equipment tags in process sequence when the inlet is not a "
            "stream diamond (e.g. T-103 receives from M-103). Used for Purpose."
        ),
    )
    notes: Optional[str] = None
    confidence: float = 0.9

    @field_validator("confidence", mode="before")
    @classmethod
    def _confidence_number(cls, value: Any) -> Any:
        if value is None or value == "":
            return 0.9
        return value


class SheetConnector(BaseModel):
    """Off-page / inter-PFD inlet or outlet connector (rule 5).

    Printed callout example::
        FLUE GAS
        TO M-703
        PFD-61712-A701

    Read as: material ``flue gas`` leaves this sheet toward equipment ``M-703``
    on drawing ``PFD-61712-A701`` (A701 → Area-A7, sheet 01 of that area).

    Match across PFDs using:
    a. remote PFD / drawing number
    b. remote (and/or local) equipment tag
    c. stream number on both sides (when printed — preferred for KG FEEDS)
    """

    direction: str = Field(
        description="'out' = stream leaving this PFD toward another; 'in' = stream arriving from another PFD"
    )
    stream_id: str = Field(
        default="",
        description="Stream diamond / HMB column on this connector (blank if not printed)",
    )
    remote_pfd: Optional[str] = Field(
        None, description="PFD / drawing number where the stream comes from or goes to"
    )
    remote_equipment: Optional[str] = Field(
        None, description="Equipment tag on the remote PFD (from/to)"
    )
    local_equipment: Optional[str] = Field(
        None, description="Equipment tag on this PFD attached to the connector"
    )
    material: Optional[str] = Field(
        None,
        description="Printed fluid / solid name on the connector (e.g. FLUE GAS)",
    )
    label: Optional[str] = Field(None, description="Raw connector text as printed")
    confidence: float = 0.8

    @field_validator("confidence", mode="before")
    @classmethod
    def _confidence_number(cls, value: Any) -> Any:
        if value is None or value == "":
            return 0.8
        return value

    @field_validator("stream_id", mode="before")
    @classmethod
    def _stream_id_str(cls, value: Any) -> Any:
        if value is None:
            return ""
        return value


class PfdExtraction(BaseModel):
    schema_version: str = "1.0"
    drawing_number: Optional[str] = None
    title: Optional[str] = None
    revision: Optional[str] = None
    page: Optional[int] = Field(
        None,
        description="1-based PDF page index when this extract is for one sheet in a multi-page PDF",
    )
    module_or_area: Optional[str] = Field(
        None,
        description=(
            "Facility area/module from PFD title block (e.g. Area-100, Area-A). "
            "Fills Equip List Module/Area column; blank when not printed."
        ),
    )
    equipment: list[EquipmentItem] = Field(default_factory=list)
    stream_ids: list[str] = Field(default_factory=list)
    connectors: list[SheetConnector] = Field(
        default_factory=list,
        description="Inter-PFD inlet/outlet connectors (rule 5)",
    )
    notes: list[str] = Field(default_factory=list)


class StreamData(BaseModel):
    """One HMB column (process stream).

    Prefer SI fields when the PFD prints °C / barg / kg/hr / kW.
    US customary fields are kept for older Fuel-Gas style sheets.
    """

    stream_id: str
    vapour_fraction: Optional[float] = None
    # SI (as printed on many modern PFDs)
    temperature_C: Optional[float] = None
    pressure_barg: Optional[float] = None
    mass_flow_kg_hr: Optional[float] = None
    enthalpy_kW: Optional[float] = None
    mass_density_kg_m3: Optional[float] = None
    # Printed actual volumetric flow (m³/h) when HMB shows it directly
    volumetric_flow_m3_hr: Optional[float] = None
    # HMB "Standard vapor volume flow" as printed (often L/min @ 0 °C, 1 atm)
    std_vapor_volume_l_min: Optional[float] = None
    # US customary
    temperature_F: Optional[float] = None
    pressure_psig: Optional[float] = None
    molar_flow_lbmol_hr: Optional[float] = None
    mass_flow_lb_hr: Optional[float] = None
    mass_density_lb_ft3: Optional[float] = None
    mass_heat_capacity: Optional[float] = None
    viscosity_cP: Optional[float] = None
    thermal_conductivity: Optional[float] = None
    surface_tension: Optional[float] = None
    std_gas_flow_mmscfd: Optional[float] = None
    enthalpy_Btu_hr: Optional[float] = None
    mole_fractions: dict[str, float] = Field(default_factory=dict)
    # HMB composition block: component name → mass flow lb/h (only non-zero rows)
    component_mass_lb_hr: dict[str, float] = Field(default_factory=dict)
    extras: dict[str, Any] = Field(default_factory=dict)


class HmbTable(BaseModel):
    schema_version: str = "1.0"
    unit_system: str = "US customary as printed on PFD"
    streams: dict[str, StreamData] = Field(default_factory=dict)
    notes: list[str] = Field(default_factory=list)


class EquipmentListRow(BaseModel):
    """Filled equipment-list row (template columns B–AD subset)."""

    equipment_type: str = ""
    equipment_modifier: str = ""
    dash: str = "-"
    system: str = ""
    number: str = ""
    parent_package: Optional[str] = None
    redundancy: Optional[str] = None
    description: str = ""
    type_name: str = ""
    module: Optional[str] = None  # Module/Area from PFD title block (rule 3); blank if absent
    capacity: Optional[str] = None
    exchanger_duty_kW: Optional[float] = None
    # Single-path → float; multi fluid (hot+cold) → "in→out:val; …" string
    differential_pressure_bar: Optional[float | str] = None
    operating_pressure_barg: Optional[float | str] = None
    operating_temperature_C: Optional[float | str] = None
    design_pressure_barg: Optional[float] = None
    design_temp_C: Optional[float] = None
    heater_motor_kW: Optional[float] = None
    comments: Optional[str] = None
    source_tag: str = ""
    inlet_streams: list[str] = Field(default_factory=list)
    outlet_streams: list[str] = Field(default_factory=list)
