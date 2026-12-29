"""SSOT (Single Source of Truth) Pydantic models for PanelCraft AI Multi-Tenant SaaS."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any, Literal, Optional

from pydantic import AfterValidator, BaseModel, ConfigDict, Field


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def _one_line(value: str) -> str:
    """Labels end up in CSV, XML, DXF and PLC source, where a control character breaks the file."""
    return " ".join("".join(ch if ch.isprintable() else " " for ch in value).split())


def _supported_phases(value: int) -> int:
    if value not in (0, 1, 3):
        raise ValueError("phases must be 3, 1 or 0 (DC)")
    return value


Label = Annotated[str, Field(max_length=200), AfterValidator(_one_line)]
RequiredLabel = Annotated[str, Field(min_length=1, max_length=200), AfterValidator(_one_line)]
Tag = Annotated[str, Field(min_length=1, max_length=40), AfterValidator(_one_line)]
Identifier = Annotated[str, Field(min_length=1, max_length=80), AfterValidator(_one_line)]


class FiniteModel(BaseModel):
    """Rejects NaN and Infinity, which would otherwise pass through every calculation."""

    model_config = ConfigDict(allow_inf_nan=False)


StandardProfile = Literal["IEC 60204-1", "KS C IEC 60364", "UL 508A"]
PowerSystem = Literal["3P_380V_60Hz", "3P_440V_60Hz", "3P_220V_60Hz", "3P_480V_60Hz", "1P_220V_60Hz"]
VendorProfile = Literal[
    "LS Electric",
    "Schneider Electric",
    "Siemens",
    "Mitsubishi Electric",
    "ABB",
    "Fuji Electric",
    "Omron",
]
PlcVendor = Literal[
    "Mitsubishi Electric",
    "LS Electric",
    "Siemens",
    "Rockwell Automation",
    "Omron",
    "Beckhoff",
]
LoadType = Literal[
    "motor_dol",
    "motor_inv",
    "servo",
    "heater",
    "solenoid_group",
    "sensor_group",
    "safety_circuit",
]
SafetyLevel = Literal["PLc", "PLd", "PLe"]
MAX_LOADS = 300
AssumedField = Literal["power_kw", "quantity", "cable_length_m"]
RevisionStatus = Literal["Draft", "In Review", "Released"]
DocumentLanguage = Literal["ko", "en"]
LlmProvider = Literal["builtin", "ollama", "openai_compat"]


class TenantOrg(BaseModel):
    """Multi-tenant manufacturer organization workspace."""

    id: Identifier
    name: RequiredLabel
    industry: Label = "Industrial Automation"
    titleblock_company: Label = ""
    default_standard: StandardProfile = "IEC 60204-1"
    default_vendor: VendorProfile = "LS Electric"
    default_plc: PlcVendor = "Mitsubishi Electric"
    created_at: str = Field(default_factory=_utc_now)


class LoadUnit(FiniteModel):
    """Functional unit / load entry in the SSOT engineering model."""

    id: Identifier
    tag: Tag = Field(description="Functional unit tag e.g. CONV_01")
    name: RequiredLabel = Field(description="Descriptive Korean/English name")
    load_type: LoadType
    power_kw: float = Field(default=0.0, ge=0.0, le=5000.0, description="Rated power of one channel in kW")
    quantity: int = Field(default=1, ge=1, le=500, description="Number of identical channels or sub-loads")
    voltage: int = Field(default=380, ge=12, le=1000, description="Operating voltage (480, 440, 380, 220, 24)")
    phases: Annotated[int, AfterValidator(_supported_phases)] = Field(
        default=3, description="3 for 3-phase, 1 for 1-phase, 0 for DC"
    )
    cable_length_m: float = Field(default=15.0, ge=1.0, le=5000.0, description="Cable run length in meters")
    power_factor: float = Field(default=0.85, gt=0.1, le=1.0)
    efficiency: float = Field(default=0.88, gt=0.1, le=1.0)
    demand_factor: float = Field(default=0.85, gt=0.1, le=1.0)
    safety_level: Optional[SafetyLevel] = None
    has_surge_suppressor: bool = True
    has_emi_filter: bool = True
    assumed: list[AssumedField] = Field(
        default_factory=list, max_length=3, description="Values the source did not state, until a person confirms them"
    )
    notes: str = Field(default="", max_length=2000)


class ProjectSettings(FiniteModel):
    standard_profile: StandardProfile = "IEC 60204-1"
    power_system: PowerSystem = "3P_380V_60Hz"
    control_voltage_dc: int = 24
    preferred_vendor: VendorProfile = "LS Electric"
    plc_vendor: PlcVendor = "Mitsubishi Electric"
    io_spare_ratio: float = Field(default=0.20, ge=0.0, le=0.50)
    ambient_temp_c: float = Field(default=35.0, ge=10.0, le=55.0)
    max_internal_temp_c: float = Field(default=45.0, ge=25.0, le=60.0)
    supply_transformer_kva: float = Field(default=500.0, ge=50.0, le=5000.0)
    supply_impedance_pct: float = Field(default=4.5, ge=2.0, le=12.0)
    feeder_length_m: float = Field(default=25.0, ge=1.0, le=500.0)
    feeder_sq_mm2: Optional[float] = Field(
        default=None, ge=1.5, le=2000.0, description="Copper cross-section per phase of an existing incoming cable; empty: the calculated one"
    )
    declared_sccr_ka: Optional[float] = Field(default=None, gt=0.0, le=200.0, description="SCCR of a tested combination (UL 508A)")
    enclosure_install_type: Literal["freestanding_all_open", "wall_mounted", "bayed_side_by_side"] = "freestanding_all_open"
    document_language: DocumentLanguage = Field(default="ko", description="Language of drawings, BOM and PLC comments")


class TooManyLoadsError(ValueError):
    """The project would become larger than a project may be."""


class Project(FiniteModel):
    id: Identifier
    tenant_id: str = "TENANT-KBAT"
    name: RequiredLabel
    client: Label = "Standard Automation Line"
    description: str = Field(default="", max_length=5000)
    settings: ProjectSettings = Field(default_factory=ProjectSettings)
    loads: list[LoadUnit] = Field(default_factory=list, max_length=MAX_LOADS)
    layout_overrides: dict[str, dict[str, float]] = Field(
        default_factory=dict,
        description="Custom user-dragged 2D mounting plate coordinates {tag: {x_mm, y_mm}}",
    )
    updated_at: str = Field(default_factory=_utc_now)

    def add_loads(self, units: list[LoadUnit]) -> None:
        if len(self.loads) + len(units) > MAX_LOADS:
            raise TooManyLoadsError(f"A project can hold at most {MAX_LOADS} loads. Divide the machine between several panels.")
        self.loads = [*self.loads, *units]


class CustomCatalogItem(FiniteModel):
    """Company-specific preferred component entry imported via Excel/CSV (tenant-scoped)."""

    id: str
    tenant_id: str = "TENANT-KBAT"
    category: Literal["MCCB", "MC", "INVERTER", "SERVO", "SMPS", "TRANSFORMER"]
    manufacturer: RequiredLabel
    part_number: RequiredLabel
    rated_value: float = Field(gt=0, description="Rated A (MCCB, MC, SMPS), kW (INVERTER, SERVO) or kVA (TRANSFORMER)")
    icu_ka: Optional[float] = Field(default=None, ge=0.0, le=200.0, description="Breaking capacity of a breaker at the voltage in use")
    spec: Label
    unit_price_krw: int = Field(default=0, ge=0)
    lead_time_days: int = Field(default=3, ge=0)
    lifecycle_status: str = "Preferred (사내표준)"


class PartName(BaseModel):
    manufacturer: RequiredLabel
    part_number: RequiredLabel


class PartPhoto(PartName):
    """Photo of a product, registered once per manufacturer and part number for a whole organization."""

    id: str
    shows: str = Field(default="", description="Product in the picture, when it is another size of the same series")
    source_page: str = Field(default="", description="Page of the manufacturer; empty for a photo a person added")
    added_by: str = ""
    created_at: str


class MakerPhotosRequest(BaseModel):
    tenant_id: Optional[str] = None
    parts: list[PartName] = Field(max_length=1000)


class MakerPhotosResponse(BaseModel):
    """What happened to each part that had no photo."""

    saved: list[PartPhoto]
    unknown: list[PartName] = Field(description="No checked picture of the manufacturer is known")
    failed: list[PartName] = Field(description="The site of the manufacturer did not deliver the picture")


class LoadCalculationResult(BaseModel):
    unit_id: str
    tag: str
    name: str
    load_type: LoadType
    iec_device_tag: str
    eplan_macro: str = "EPLAN_M_GENERIC.ema"
    eplan_macro_variant: str = "A"
    rated_current_a: float
    design_current_a: float
    starting_current_a: float
    voltage_v: int
    phases: int
    quantity: int
    wire_sq: float
    wire_parallel: int = Field(default=1, description="Conductors per phase")
    wire_awg: str = "16 AWG"
    wire_ampacity_a: float = Field(description="Permissible current Iz after correction factors")
    voltage_drop_pct: float
    breaker_rating_a: int | float
    breaker_icu_ka: int | float = Field(default=0, description="0 when the breaking capacity is not known")
    breaker_part: str
    breaker_tag: str
    source_tag: str = Field(default="-Q0", description="Supply of the circuit: -Q0, the transformer -T1 or the 24 V supply -G1")
    safety_tags: list[str] = Field(default_factory=list, description="Safety contactors whose main contacts feed the circuit, in series")
    switch_tag: Optional[str] = Field(default=None, description="Contactor or drive")
    relay_tag: Optional[str] = Field(default=None, description="Interposing relays between the PLC outputs and the coils")
    coil_pull_in_a: float = Field(default=0.0, description="Current at 24 V DC on one switching contact while its contactors close")
    contactor_part: Optional[str] = None
    drive_part: Optional[str] = None
    dc24v_current_a: float = 0.0
    heat_loss_w: float = 0.0
    formula_trace: str = ""


class SelectivityBranchItem(BaseModel):
    """IEC 60909 branch fault level & IEC 60364-5-53 upstream/downstream breaker selectivity."""

    tag: str
    name: str
    upstream_tag: str = "-Q0"
    upstream_part: str
    upstream_rating_a: int | float
    downstream_part: str
    downstream_rating_a: int | float
    downstream_icu_ka: int | float
    ik3_branch_ka: float = Field(description="Prospective fault current at the branch breaker")
    ik1_end_a: Optional[float] = Field(default=None, description="Lowest earth fault current at the load; empty behind a drive")
    selectivity_ratio: float
    coordination_status: Literal["TOTAL", "PARTIAL", "NON_SELECTIVE"]
    breaking_ok: bool
    note: str = ""


class ThermalAnalysis(BaseModel):
    """IEC 60890 enclosure surface dissipation & precision cooling equipment sizing."""

    enclosure_w_mm: int
    enclosure_h_mm: int
    enclosure_d_mm: int
    install_type: str
    effective_surface_m2: float
    natural_dissipation_w: float
    net_cooling_required_w: float
    predicted_uncooled_temp_c: float
    predicted_cooled_temp_c: float
    required_airflow_m3h: float
    cooling_mode: Literal["NATURAL", "FILTER_FAN", "PANEL_AC"]
    recommended_cooling_part: str
    recommended_cooling_capacity_w: int = Field(description="Total of all cooling units")
    cooling_units: int = 1
    cooling_sufficient: bool = Field(description="False when no catalog solution keeps the temperature limit")
    thermal_margin_c: float


class SupplyCircuit(BaseModel):
    """Supply of the panel's own equipment: transformer, busbar behind it, 24 V supplies, fans or coolers, PLC racks."""

    device_tag: str
    name: str
    source_tag: str = Field(description="-Q0 or the transformer -T1")
    voltage_v: int
    phases: int
    current_a: float
    breaker_tag: str
    breaker_part: str
    breaker_rating_a: int | float
    breaker_icu_ka: int | float = Field(default=0, description="0 when the breaking capacity is not known")
    fault_ka: float = Field(default=0.0, description="Prospective short-circuit current at the breaker")
    wire_sq: float
    wire_parallel: int = 1
    wire_awg: str
    field: bool = Field(default=False, description="The device is not on the mounting plate, so the circuit uses terminals of -X1")


class SafetyGroup(BaseModel):
    """Main contacts of the safety contactors, between a supply and the breakers of its motors and drives."""

    source_tag: str = Field(description="-Q0 or the transformer -T1")
    switch_tags: list[str] = Field(description="Contactors in series, from the supply to the loads")
    contactor_part: str
    contactor_rating_a: int | float
    voltage_v: int
    phases: int
    current_a: float = Field(description="Rated current of all motors and drives behind the contactors")
    wire_sq: float
    wire_parallel: int = 1
    wire_awg: str


UnresolvedItem = Literal[
    "breaker", "contactor", "drive", "wire", "emi_filter", "smps", "transformer", "plc_rack"
]


class UnresolvedPart(BaseModel):
    """A part the catalog cannot supply. The design is incomplete until someone chooses one."""

    item: UnresolvedItem
    target_tag: str
    required: str


class PowerSummary(BaseModel):
    system_voltage_v: int
    phases: int
    total_connected_kw: float
    total_demand_kw: float
    total_rated_current_a: float
    total_demand_current_a: float
    main_breaker_rating_a: int | float
    main_breaker_icu_ka: int | float = 25
    main_breaker_part: str
    main_wire_sq: float
    main_wire_parallel: int = 1
    main_wire_awg: str = "10 AWG"
    main_wire_ampacity_a: float
    main_wire_voltage_drop_pct: float = 0.0
    panel_sccr_ka: float = Field(description="Lowest breaking capacity on the incoming voltage, or the UL 508A rating; 0 when unknown")
    sccr_basis: str = ""
    ik3_main_ka: float = 0.0
    ip_peak_ka: float = 0.0
    ik1_min_ka: float = 0.0
    feeder_sq_mm2: float = Field(default=0.0, description="Cross-section per phase used for the fault currents")
    feeder_sq_assumed: bool = Field(default=True, description="Calculated here, not the size of an existing cable")
    ik3_without_feeder_ka: float = Field(default=0.0, description="Highest possible fault current: directly at the supply transformer")
    main_breaking_margin_pct: float = 0.0
    selectivity_summary: str = ""
    selectivity_checks: list[SelectivityBranchItem] = Field(default_factory=list)
    thermal_analysis: Optional[ThermalAnalysis] = None
    transformer_part: Optional[str] = None
    transformer_kva: float = 0.0
    transformer_phases: int = 0
    supply_circuits: list[SupplyCircuit] = Field(default_factory=list)
    safety_groups: list[SafetyGroup] = Field(default_factory=list)
    total_dc24v_current_a: float
    smps_required_a: float
    smps_selected_part: str
    smps_capacity_a: float = Field(description="Total of all supplies")
    smps_count: int = 1
    smps_on_mains: bool = Field(description="False when the 24 V supply is fed by the step-down transformer")
    total_heat_loss_w: float
    cooling_required_m3h: float
    cooling_solution: str
    enclosure_size_mm: str
    enclosure_part: str
    unresolved_parts: list[UnresolvedPart] = Field(default_factory=list)


class BomItem(BaseModel):
    line_no: int
    category: str
    iec_tags: list[str]
    manufacturer: str
    part_number: str
    spec: str
    quantity: int
    unit: str = "EA"
    unit_price_krw: int
    total_price_krw: int
    lead_time_days: int
    lifecycle_status: str = Field(default="Catalog part", description="How far the part number is confirmed")


class PlcModule(BaseModel):
    slot: int
    module_type: str
    part_number: str
    manufacturer: str
    description: str
    channels: int
    used_channels: int
    start_address: str
    end_address: str


SignalRole = Literal[
    "POWER_OK", "AUTO_MODE", "START_PB", "STOP_PB", "RESET_PB",
    "LAMP_GREEN", "LAMP_AMBER", "LAMP_RED", "BUZZER",
    "RUN_FEEDBACK", "OVERLOAD_TRIP", "RUN_COMMAND",
    "DRIVE_RUNNING", "DRIVE_FAULT", "DRIVE_FORWARD", "DRIVE_RESET", "SPEED_REFERENCE",
    "SERVO_READY", "SERVO_ALARM", "SERVO_HOME", "SERVO_ON", "SERVO_RESET",
    "OVERTEMPERATURE", "HEATER_ENABLE", "TEMPERATURE",
    "VALVE", "SENSOR",
    "SAFETY_OK", "ESTOP_STATUS", "SAFETY_RESET",
]


class PlcChannel(BaseModel):
    channel_id: str
    io_type: Literal["DI", "DO", "AI", "AO"]
    plc_address: str
    slot: int
    point_index: int
    terminal_tag: str
    wire_number: str
    unit_tag: str
    signal_name: str
    role: SignalRole
    symbol: str = Field(description="PLC variable name, unique in the project")
    relay_tag: Optional[str] = Field(default=None, description="Interposing relay switched by this output")
    voltage: str = "DC 24V"


class TerminalRow(BaseModel):
    strip: str
    terminal_no: int
    wire_number: str
    wire_sq: float
    wire_color: str
    from_device: str
    to_device: str
    signal: str


class RuleCheckItem(BaseModel):
    rule_id: str
    severity: Literal["ERROR", "WARNING", "INFO"]
    category: Literal["ERC", "DRC", "SAFETY", "THERMAL", "AI_REVIEW"]
    standard_ref: str
    target_tag: str
    title: str
    detail: str
    recommendation: str
    title_en: str
    detail_en: str
    recommendation_en: str


class SchematicSheet(BaseModel):
    sheet_no: int
    code: str
    title: str
    svg: str


class LayoutComponent(BaseModel):
    tag: str
    label: str
    part_number: str
    zone: Literal["POWER", "DRIVE", "CONTROL", "TERMINAL"]
    x_mm: float
    y_mm: float
    w_mm: float
    h_mm: float
    d_mm: float
    heat_w: float = 0.0
    clearance_mm: float = 0.0
    unit_tag: str = Field(default="", description="Load this component belongs to")


class LayoutIssue(BaseModel):
    severity: Literal["ERROR", "WARNING"]
    code: str
    targets: list[str]
    message: str
    message_ko: str


class WireLengthEstimate(BaseModel):
    wire_sq: float
    wire_awg: str
    purpose: str
    route_count: int
    total_length_m: float
    unit_price_per_m_krw: int
    total_price_krw: int


class PanelLayout(BaseModel):
    enclosure_w_mm: int
    enclosure_h_mm: int
    enclosure_d_mm: int
    plate_w_mm: int
    plate_h_mm: int
    utilization_pct: float
    power_zone_separation_mm: int = 60
    components: list[LayoutComponent]
    layout_issues: list[LayoutIssue] = Field(default_factory=list)
    wire_length_summary: list[WireLengthEstimate] = Field(default_factory=list)
    total_panel_wire_m: float = 0.0
    svg: str
    svg_thermal: str


class ComputedDesign(BaseModel):
    project: Project
    tenant_name: str = "PanelCraft Organization"
    revision_tag: str = Field(default="", description="Part of the file names of a stored revision")
    document_status: str = Field(default="", description="Printed on the exported documents")
    power_summary: PowerSummary
    load_calculations: list[LoadCalculationResult]
    bom: list[BomItem]
    bom_total_krw: int
    plc_modules: list[PlcModule]
    plc_channels: list[PlcChannel]
    plc_st_code: str
    terminals: list[TerminalRow]
    rule_checks: list[RuleCheckItem]
    schematic_sheets: list[SchematicSheet]
    panel_layout: PanelLayout


class RevisionRecord(BaseModel):
    id: str
    project_id: str
    version_tag: str
    status: RevisionStatus = "Draft"
    author: str = "Controls Engineer"
    summary: str = ""
    created_at: str
    bom_total_krw: int
    total_io_points: int
    error_count: int
    release_reason: str = Field(default="", description="Why it was released although checks failed")
    released_by: str = ""
    released_at: str = ""
    has_documents: bool = Field(default=False, description="The computed design is stored and can be exported unchanged")
    snapshot_json: dict[str, Any]


class LlmConfig(FiniteModel):
    provider: LlmProvider = "builtin"
    base_url: str = Field(default="https://api.openai.com/v1", max_length=500)
    model: str = Field(default="gpt-4o-mini", max_length=200)
    api_key: str = Field(default="", max_length=500, description="Write-only: never returned by the API")
    temperature: float = Field(default=0.1, ge=0.0, le=1.0)
    timeout_sec: int = Field(default=25, ge=5, le=120)
    has_api_key: bool = Field(default=False, description="A key is stored. Send it back unchanged to keep that key")
    server_default: bool = Field(default=False, description="Comes from the server environment")

    def masked(self, show_address: bool = True) -> LlmConfig:
        """Copy that is safe to send to a client."""
        return self.model_copy(
            update={
                "api_key": "",
                "has_api_key": bool(self.api_key),
                "base_url": self.base_url if show_address else "",
            }
        )


class CopilotParseRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=100_000)
    tenant_id: str = "TENANT-KBAT"
    preferred_vendor: Optional[VendorProfile] = None
    plc_vendor: Optional[PlcVendor] = None
    project_name: Optional[Label] = None
    document_language: Optional[DocumentLanguage] = Field(default=None, description="Follows the language of the text when empty")


class CopilotParseResponse(BaseModel):
    suggested_project: Project
    extracted_notes: list[str]
    confidence: Optional[float] = Field(
        default=None, description="Share of the load ratings and quantities that were stated, not assumed"
    )
    engine_used: str = "Offline Deterministic Parser"


class InterlockRequest(BaseModel):
    requirement_text: str = Field(min_length=1, max_length=20_000)


class InterlockRule(BaseModel):
    alarm_code: str
    condition: str
    action: str
    reset_policy: str
    related_io: list[str] = Field(default_factory=list)


class InterlockResponse(BaseModel):
    st_code: str
    alarms: list[InterlockRule]
    engine_used: str
    notes: list[str]


class ImportLoadsResponse(BaseModel):
    imported_count: int
    skipped_rows: int
    warnings: list[str]
    design: ComputedDesign


class ImportCatalogResponse(BaseModel):
    imported_count: int
    total_custom_items: int
    warnings: list[str]
    items: list[CustomCatalogItem]


class UpdateConfig(BaseModel):
    github_repo: str = Field(default="MinaryHub/panelcraft-ai", pattern=r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
    channel: Literal["stable", "beta"] = "stable"
    auto_check_on_startup: bool = True


class UpdateCheckResponse(BaseModel):
    status: Literal["up_to_date", "update_available", "check_failed"]
    current_version: str
    latest_version: str
    update_available: bool
    release_url: str
    release_notes: str = ""
    published_at: str = ""
    assets: list[dict[str, Any]] = Field(default_factory=list)
    checked_at: str
    message: str


class AppVersionInfo(BaseModel):
    app_version: str
    os: str
    os_release: str
    arch: str
    python_version: str
    update_config: UpdateConfig
    github_links: dict[str, str]
    changelog: list[dict[str, Any]]


class CircuitMacroTemplate(BaseModel):
    macro_id: str
    eplan_file: str
    name_en: str
    name_ko: str
    category: str
    description_en: str
    description_ko: str
    loads: list[dict[str, Any]]


class AuditLogEntry(BaseModel):
    id: str
    tenant_id: str
    project_id: str
    action: str
    actor: str
    detail: str
    created_at: str


UserRole = Literal["admin", "reviewer", "designer", "viewer"]


Email = Annotated[str, Field(max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")]
NewPassword = Annotated[str, Field(min_length=10, max_length=128)]


class UserPublic(BaseModel):
    id: str
    email: str
    full_name: str
    role: UserRole
    tenant_id: str
    permissions: list[str] = Field(default_factory=list)
    created_at: str
    is_active: bool = True
    is_platform_admin: bool = False


class AuthRegisterRequest(BaseModel):
    """Sign-up creates a new organization whose first administrator is the caller."""

    model_config = ConfigDict(extra="forbid")

    email: Email
    password: NewPassword
    full_name: RequiredLabel
    organization_name: RequiredLabel


class CreateUserRequest(BaseModel):
    """An administrator adds a member to their own organization."""

    model_config = ConfigDict(extra="forbid")

    email: Email
    password: NewPassword
    full_name: RequiredLabel
    role: UserRole = "designer"


class UpdateUserAccessRequest(BaseModel):
    role: UserRole
    is_active: bool = True


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(max_length=128)
    new_password: NewPassword


class AuthLoginRequest(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=128)


class AuthTokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"  # noqa: S105
    user: UserPublic


class LayoutPosition(FiniteModel):
    x_mm: float = Field(ge=0, le=10_000)
    y_mm: float = Field(ge=0, le=10_000)


class LayoutPositionsUpdateRequest(BaseModel):
    positions: dict[Tag, LayoutPosition] = Field(min_length=1, max_length=2000)


class CreateRevisionRequest(BaseModel):
    version_tag: RequiredLabel
    status: RevisionStatus = "Draft"
    author: Label = ""
    summary: str = Field(default="", max_length=2000)
    release_reason: str = Field(default="", max_length=1000)


class RevisionStatusRequest(BaseModel):
    status: RevisionStatus
    release_reason: str = Field(default="", max_length=1000)


class CustomEplanMacro(BaseModel):
    """Company-specific EPLAN Electric P8 .ema window macro template & placeholder mapping."""

    id: str
    tenant_id: str = "TENANT-KBAT"
    macro_code: str = Field(..., description="Internal macro ID e.g. KBAT-VFD-01")
    eplan_file: str = Field(..., description="EPLAN .ema path e.g. $(MD_MACROS)\\KBAT\\VFD_3P.ema")
    variant: str = Field(default="A", description="EPLAN Macro Variant A..P")
    representation_type: Literal["Multi-line", "Single-line", "Panel layout", "Overview"] = "Multi-line"
    target_load_type: LoadType
    name: str
    description: str = ""
    placeholder_vars: dict[str, str] = Field(default_factory=dict)
    updated_at: str = Field(default_factory=_utc_now)


class CustomEplanMacroRequest(BaseModel):
    id: Optional[Label] = None
    tenant_id: Optional[str] = None
    macro_code: RequiredLabel
    eplan_file: RequiredLabel
    variant: str = Field(default="A", pattern=r"^\s*[A-Pa-p]")
    representation_type: Literal["Multi-line", "Single-line", "Panel layout", "Overview"] = "Multi-line"
    target_load_type: LoadType
    name: RequiredLabel
    description: str = Field(default="", max_length=2000)
    placeholder_vars: dict[Label, Label] = Field(default_factory=dict, max_length=100)



