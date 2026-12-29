"""Model Context Protocol server: JSON-RPC 2.0 over stdio and over HTTP (POST /mcp).

Every tool and resource runs with the rights of a :class:`Principal`, exactly like the REST API.
The stdio transport is started by the person who owns the local workspace:

    python3 -m backend.mcp_server
"""

from __future__ import annotations

import json
import logging
import sys
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Optional, get_args

from fastapi import HTTPException
from pydantic import ValidationError

from backend.auth import LOCAL_PRINCIPAL, Principal
from backend.engine.calculator import POWER_SYSTEM_SPECS
from backend.engine.copilot import DC_LOADS, SpecNotUnderstoodError, generate_interlock_code, parse_nl_spec
from backend.engine.macros import STANDARD_MACROS, instantiate_macro_units
from backend.exporters import TEXT_FORMATS, UnknownFormatError, render_artifact
from backend.models import (
    ComputedDesign,
    CopilotParseRequest,
    DocumentLanguage,
    LoadType,
    LoadUnit,
    PlcVendor,
    PowerSystem,
    Project,
    ProjectSettings,
    SafetyLevel,
    StandardProfile,
    TooManyLoadsError,
    VendorProfile,
)
from backend.pipeline import compute_full_design
from backend.storage import (
    ConflictError,
    get_llm_config,
    get_project,
    get_tenant,
    init_db,
    list_custom_macros,
    list_projects,
    list_tenants,
    record_audit_log,
    save_project,
)
from backend.version import get_app_version

MCP_PROTOCOL_VERSION = "2025-06-18"
SUPPORTED_VERSIONS = (MCP_PROTOCOL_VERSION, "2025-03-26", "2024-11-05")
MAX_BATCH = 50

logger = logging.getLogger("panelcraft.mcp")

Args = dict[str, Any]


class McpError(Exception):
    """A problem the caller can fix. The message is sent to the client."""


# -- shared steps ------------------------------------------------------------------


def _project_of(args: Args, principal: Principal) -> Project:
    project_id = args["project_id"]
    project = get_project(project_id)
    if not project or not principal.can_access(project.tenant_id):
        raise McpError(f"Project not found: {project_id}")
    return project


def _save(project: Project, principal: Principal, action: str, detail: str, *, new: bool = False) -> ComputedDesign:
    """Validate, compute, save and log a changed project. Nothing is saved if it cannot be computed."""
    actor = principal.require("edit_project")
    validated = Project.model_validate(project.model_dump())
    design = compute_full_design(validated)
    save_project(validated, expected_updated_at=None if new else project.updated_at)
    record_audit_log(validated.tenant_id, validated.id, action, f"{detail} via MCP", actor=actor)
    return design


def _count(design: ComputedDesign, severity: str) -> int:
    return sum(1 for rule in design.rule_checks if rule.severity == severity)


def _summary(design: ComputedDesign) -> dict[str, Any]:
    p, s, layout = design.project, design.power_summary, design.panel_layout
    wire = f"{s.main_wire_parallel} x {s.main_wire_sq:g} mm2" if s.main_wire_parallel > 1 else f"{s.main_wire_sq:g} mm2"
    return {
        "project_id": p.id,
        "project_name": p.name,
        "tenant_id": p.tenant_id,
        "standard": p.settings.standard_profile,
        "power_system": p.settings.power_system,
        "preferred_vendor": p.settings.preferred_vendor,
        "plc_vendor": p.settings.plc_vendor,
        "power_summary": {
            "total_connected_kw": s.total_connected_kw,
            "total_demand_kw": s.total_demand_kw,
            "total_demand_current_a": s.total_demand_current_a,
            "main_breaker": f"{s.main_breaker_part} ({s.main_breaker_rating_a} A, Icu {s.main_breaker_icu_ka} kA)",
            "main_wire": f"{wire} ({s.main_wire_awg})",
            "panel_sccr_ka": s.panel_sccr_ka,
            "sccr_basis": s.sccr_basis,
            "main_wire_ampacity_a": s.main_wire_ampacity_a,
            "supply_feeder_sq_mm2": s.feeder_sq_mm2,
            "supply_feeder_assumed": s.feeder_sq_assumed,
            "transformer": f"{s.transformer_part} ({s.transformer_kva:g} kVA)" if s.transformer_part else None,
            "smps": f"{s.smps_count} x {s.smps_selected_part} ({s.total_dc24v_current_a} A of {s.smps_capacity_a} A)",
        },
        "supply_circuits": [circuit.model_dump() for circuit in s.supply_circuits],
        "safety_contactors": [group.model_dump() for group in s.safety_groups],
        "unresolved_parts": [part.model_dump() for part in s.unresolved_parts],
        "iec60909_short_circuit": {
            "ik3_main_ka": s.ik3_main_ka,
            "ip_peak_ka": s.ip_peak_ka,
            "ik1_min_ka": s.ik1_min_ka,
            "main_breaking_margin_pct": s.main_breaking_margin_pct,
            "selectivity_summary": s.selectivity_summary,
            "branches": [check.model_dump() for check in s.selectivity_checks],
        },
        "iec60890_thermal": s.thermal_analysis.model_dump() if s.thermal_analysis else None,
        "plc_io": {"modules_count": len(design.plc_modules), "active_channels": len(design.plc_channels)},
        "mounting_plate_2d": {
            "enclosure": s.enclosure_part,
            "size_mm": s.enclosure_size_mm,
            "utilization_pct": layout.utilization_pct,
            "total_panel_wire_m": layout.total_panel_wire_m,
            "layout_issues": [issue.model_dump() for issue in layout.layout_issues],
        },
        "bom": {"line_items": len(design.bom), "total_krw": design.bom_total_krw},
        "verification": {
            "errors": _count(design, "ERROR"),
            "warnings": _count(design, "WARNING"),
            "total_checks": len(design.rule_checks),
        },
        "schematic_sheets": [f"{sheet.code}: {sheet.title}" for sheet in design.schematic_sheets],
    }


# -- tools -------------------------------------------------------------------------


def _list_tenants(_args: Args, principal: Principal) -> dict[str, Any]:
    return {"tenants": [t.model_dump() for t in list_tenants() if principal.can_access(t.id)]}


def _list_projects(args: Args, principal: Principal) -> dict[str, Any]:
    tenant = principal.resolve_tenant(args["tenant_id"]) if args.get("tenant_id") else principal.tenant_filter
    return {
        "projects": [
            {
                "id": p.id, "tenant_id": p.tenant_id, "name": p.name, "client": p.client,
                "power_system": p.settings.power_system, "standard": p.settings.standard_profile,
                "vendor": p.settings.preferred_vendor, "plc_vendor": p.settings.plc_vendor, "load_count": len(p.loads),
            }
            for p in list_projects(tenant_id=tenant)
        ]
    }


def _design_summary(args: Args, principal: Principal) -> dict[str, Any]:
    return _summary(compute_full_design(_project_of(args, principal)))


def _create_project(args: Args, principal: Principal) -> dict[str, Any]:
    principal.require("edit_project")
    tenant = principal.resolve_tenant(args.get("tenant_id"))
    if get_tenant(tenant) is None:
        raise McpError(f"Organization not found: {tenant}")
    request = CopilotParseRequest(prompt=args["spec_text"], tenant_id=tenant, project_name=args.get("project_name"))
    parsed = parse_nl_spec(request, llm_cfg=get_llm_config(tenant))
    project = parsed.suggested_project
    if args.get("client"):
        project.client = args["client"]
    design = _save(project, principal, "MCP_RFP_CREATED", f"Created the project from a specification ({len(project.loads)} loads)", new=True)
    return {"engine_used": parsed.engine_used, "extracted_notes": parsed.extracted_notes, "design_summary": _summary(design)}


def _add_load(args: Args, principal: Principal) -> dict[str, Any]:
    principal.require("edit_project")
    project = _project_of(args, principal)
    if any(load.tag.upper() == args["tag"].strip().upper() for load in project.loads):
        raise McpError(f"The tag {args['tag']} is already used in this project.")
    kind = args["load_type"]
    volts, phases = POWER_SYSTEM_SPECS[project.settings.power_system]
    if kind == "servo":
        volts, phases = 220, 1
    values = {key: value for key, value in args.items() if key != "project_id"}
    if kind in DC_LOADS:
        values.update(voltage=24, phases=0, power_kw=0.0)
    if kind == "safety_circuit":
        values.setdefault("safety_level", "PLd")
    unit = LoadUnit(**{"id": f"mcp_{uuid.uuid4().hex[:12]}", "power_kw": 1.5, "voltage": volts, "phases": phases, **values})
    project.add_loads([unit])
    design = _save(project, principal, "MCP_LOAD_ADDED", f"Added load {unit.tag} ({unit.load_type})")
    return {"added_unit": unit.model_dump(), "design_summary": _summary(design)}


def _apply_macro(args: Args, principal: Principal) -> dict[str, Any]:
    principal.require("edit_project")
    project = _project_of(args, principal)
    units = instantiate_macro_units(args["macro_id"], project)
    project.add_loads(units)
    design = _save(project, principal, "MCP_MACRO_APPLIED", f"Inserted macro {args['macro_id']} (+{len(units)} units)")
    return {"macro_id": args["macro_id"], "inserted_tags": [u.tag for u in units], "design_summary": _summary(design)}


def _change_settings(args: Args, principal: Principal) -> dict[str, Any]:
    principal.require("edit_project")
    project = _project_of(args, principal)
    changes = {key: value for key, value in args.items() if key != "project_id"}
    if not changes:
        raise McpError("Name at least one setting to change.")
    for key in ("feeder_sq_mm2", "declared_sccr_ka"):
        if changes.get(key) == 0:
            changes[key] = None
    project.settings = ProjectSettings.model_validate({**project.settings.model_dump(), **changes})
    detail = ", ".join(f"{key}={value}" for key, value in changes.items())
    return _summary(_save(project, principal, "MCP_SETTINGS_UPDATED", f"Changed settings: {detail}"))


def _verify(args: Args, principal: Principal) -> dict[str, Any]:
    design = compute_full_design(_project_of(args, principal))
    return {
        "project_id": design.project.id,
        "errors": _count(design, "ERROR"),
        "warnings": _count(design, "WARNING"),
        "checks": [rule.model_dump() for rule in design.rule_checks],
    }


def _schedules(args: Args, principal: Principal) -> dict[str, Any]:
    design = compute_full_design(_project_of(args, principal))
    return {
        "project_id": design.project.id,
        "bom_total_krw": design.bom_total_krw,
        "bom": [item.model_dump() for item in design.bom],
        "plc_modules": [module.model_dump() for module in design.plc_modules],
        "plc_channels": [channel.model_dump() for channel in design.plc_channels],
    }


def _interlock(args: Args, principal: Principal) -> dict[str, Any]:
    project = _project_of(args, principal)
    result = generate_interlock_code(compute_full_design(project), args["requirement_text"], llm_cfg=get_llm_config(project.tenant_id))
    return result.model_dump()


def _move_component(args: Args, principal: Principal) -> dict[str, Any]:
    principal.require("edit_project")
    project = _project_of(args, principal)
    if args.get("reset"):
        project.layout_overrides = {}
        action, detail = "MCP_LAYOUT_RESET", "Reset the mounting plate to automatic placement"
    else:
        if not all(key in args for key in ("tag", "x_mm", "y_mm")):
            raise McpError("Provide tag, x_mm and y_mm, or reset=true.")
        tag = args["tag"]
        if tag not in {c.tag for c in compute_full_design(project).panel_layout.components}:
            raise McpError(f"Not on the mounting plate: {tag}")
        project.layout_overrides[tag] = {"x_mm": round(args["x_mm"], 1), "y_mm": round(args["y_mm"], 1)}
        action, detail = "MCP_LAYOUT_MOVED", f"Moved {tag} to ({args['x_mm']:g}, {args['y_mm']:g}) mm"
    layout = _save(project, principal, action, detail).panel_layout
    return {
        "project_id": project.id,
        "utilization_pct": layout.utilization_pct,
        "total_panel_wire_m": layout.total_panel_wire_m,
        "layout_issues": [issue.model_dump() for issue in layout.layout_issues],
        "wire_length_summary": [wire.model_dump() for wire in layout.wire_length_summary],
    }


def _export(args: Args, principal: Principal) -> dict[str, Any]:
    project = _project_of(args, principal)
    macros = list_custom_macros(tenant_id=project.tenant_id)
    design = compute_full_design(project, custom_macros=macros)
    artifact = render_artifact(design, args["format"], macros, sheet=args.get("sheet", 1), macro_file=args.get("macro_file"))
    assert isinstance(artifact.content, str)
    return {
        "filename": artifact.filename, "format": args["format"],
        "size_bytes": len(artifact.content.encode("utf-8")), "content": artifact.content,
    }


# -- tool definitions ----------------------------------------------------------------


@dataclass(frozen=True)
class _Tool:
    name: str
    description: str
    run: Callable[[Args, Principal], dict[str, Any]]
    properties: dict[str, dict[str, Any]]
    required: tuple[str, ...] = ()
    changes_data: bool = False

    def definition(self) -> dict[str, Any]:
        schema: dict[str, Any] = {"type": "object", "properties": self.properties, "additionalProperties": False}
        if self.required:
            schema["required"] = list(self.required)
        return {
            "name": self.name,
            "description": self.description,
            "inputSchema": schema,
            "annotations": {"readOnlyHint": not self.changes_data, "destructiveHint": False, "openWorldHint": False},
        }


def _text(description: str, **more: Any) -> dict[str, Any]:
    return {"type": "string", "description": description, **more}


def _choice(literal: Any) -> dict[str, Any]:
    return {"type": "string", "enum": list(get_args(literal))}


def _numeric(description: str, minimum: float, maximum: float, kind: str = "number") -> dict[str, Any]:
    return {"type": kind, "description": description, "minimum": minimum, "maximum": maximum}


_PROJECT_ID = {"project_id": _text("Project id, e.g. PRJ-BAT01. list_projects returns the ids.")}

_TOOLS: dict[str, _Tool] = {
    tool.name: tool
    for tool in (
        _Tool("list_tenants", "List the organizations you can access, with their default standard and vendors.", _list_tenants, {}),
        _Tool(
            "list_projects", "List control panel projects.", _list_projects,
            {"tenant_id": _text("Only projects of this organization.")},
        ),
        _Tool(
            "get_panel_design_summary",
            "Calculate a project: electrical sizing, short circuit (IEC 60909), enclosure temperature (IEC 60890), PLC I/O, "
            "mounting plate and the number of verification findings.",
            _design_summary, _PROJECT_ID, ("project_id",),
        ),
        _Tool(
            "create_project_from_rfp",
            "Create a project from a specification in English or Korean. Values the text does not state are assumed and listed in extracted_notes.",
            _create_project,
            {
                "spec_text": _text("Specification or RFP text that names the loads with power and quantity.", maxLength=100_000),
                "project_name": _text("Name of the new project."),
                "client": _text("Client or plant name."),
                "tenant_id": _text("Organization that owns the project. Default: your own."),
            },
            ("spec_text",), changes_data=True,
        ),
        _Tool(
            "add_load_unit", "Add a load to a project and recalculate it.", _add_load,
            {
                **_PROJECT_ID,
                "tag": _text("Unique tag, e.g. CONV_05."),
                "name": _text("Description of the load."),
                "load_type": _choice(LoadType),
                "power_kw": _numeric("Rated power of one unit in kW. Default 1.5, ignored for DC loads.", 0, 5000),
                "quantity": _numeric("Number of identical units. Default 1.", 1, 500, "integer"),
                "voltage": _numeric("Voltage in V. Default: supply of the panel, 220 V for servo drives, 24 V for DC loads.", 12, 1000, "integer"),
                "phases": {"type": "integer", "enum": [1, 3]},
                "cable_length_m": _numeric("Cable length in m. Default 15.", 1, 5000),
                "safety_level": _choice(SafetyLevel),
            },
            ("project_id", "tag", "name", "load_type"), changes_data=True,
        ),
        _Tool(
            "apply_circuit_macro", "Insert a standard circuit module into a project: " + ", ".join(f"{m.macro_id} ({m.name_en})" for m in STANDARD_MACROS) + ".",
            _apply_macro,
            {**_PROJECT_ID, "macro_id": {"type": "string", "enum": [m.macro_id for m in STANDARD_MACROS]}},
            ("project_id", "macro_id"), changes_data=True,
        ),
        _Tool(
            "switch_panel_vendor_or_standard",
            "Change vendors, standard, supply or ambient conditions of a project and recalculate it. The change is saved.",
            _change_settings,
            {
                **_PROJECT_ID,
                "preferred_vendor": _choice(VendorProfile),
                "plc_vendor": _choice(PlcVendor),
                "standard_profile": _choice(StandardProfile),
                "power_system": _choice(PowerSystem),
                "ambient_temp_c": _numeric("Ambient temperature in °C.", 10, 55),
                "supply_transformer_kva": _numeric("Rated power of the supply transformer.", 50, 5000),
                "supply_impedance_pct": _numeric("Short-circuit voltage of the supply transformer in %.", 2, 12),
                "feeder_length_m": _numeric("Length of the incoming cable.", 1, 500),
                "feeder_sq_mm2": _numeric("Cross-section of one conductor of the existing incoming cable in mm2. 0: not known, the calculated size is used.", 0, 2000),
                "declared_sccr_ka": _numeric("Tested or certified short-circuit rating of the panel in kA. 0: none, the lowest rating of the parts is used.", 0, 200),
                "enclosure_install_type": {"type": "string", "enum": ["freestanding_all_open", "wall_mounted", "bayed_side_by_side"]},
                "document_language": _choice(DocumentLanguage),
            },
            ("project_id",), changes_data=True,
        ),
        _Tool(
            "run_engineering_verification",
            "Run the electrical, design, safety, thermal and layout checks of a project. Returns each finding with its recommendation.",
            _verify, _PROJECT_ID, ("project_id",),
        ),
        _Tool("get_bom_and_io_schedule", "Get the bill of materials, the PLC rack and the I/O list of a project.", _schedules, _PROJECT_ID, ("project_id",)),
        _Tool(
            "generate_plc_interlock_st",
            "Write IEC 61131-3 Structured Text for interlocks and latched alarms, connected to the PLC symbols of the project.",
            _interlock,
            {**_PROJECT_ID, "requirement_text": _text("Interlock and alarm requirements in English or Korean.", maxLength=20_000)},
            ("project_id", "requirement_text"),
        ),
        _Tool(
            "move_mounting_plate_component",
            "Move a component on the mounting plate, or reset all positions. Returns collisions (LAY-001 to LAY-005) and wire lengths.",
            _move_component,
            {
                **_PROJECT_ID,
                "tag": _text("Device tag, e.g. -Q0."),
                "x_mm": _numeric("Distance from the left edge of the plate.", 0, 10_000),
                "y_mm": _numeric("Distance from the top edge of the plate.", 0, 10_000),
                "reset": {"type": "boolean", "description": "True discards all manual positions."},
            },
            ("project_id",), changes_data=True,
        ),
        _Tool(
            "export_engineering_artifact", "Create a deliverable of a project and return its text.", _export,
            {
                **_PROJECT_ID,
                "format": {"type": "string", "enum": TEXT_FORMATS},
                "macro_file": _text("Macro file for format eplan_ema. Default: the macro of the first circuit."),
                "sheet": _numeric("Sheet number for format svg.", 1, 500, "integer"),
            },
            ("project_id", "format"),
        ),
    )
}
MCP_TOOLS = [tool.definition() for tool in _TOOLS.values()]

_JSON_TYPES: dict[str, tuple[type, ...]] = {"string": (str,), "number": (int, float), "integer": (int,), "boolean": (bool,)}


def _check_arguments(tool: _Tool, args: Any) -> Args:
    """Check the arguments against the published schema."""
    if not isinstance(args, dict):
        raise McpError("The arguments must be an object.")
    unknown = sorted(set(args) - set(tool.properties))
    if unknown:
        raise McpError(f"Unknown arguments: {', '.join(unknown)}")
    checked = {key: value for key, value in args.items() if value is not None}
    for key, value in checked.items():
        rule = tool.properties[key]
        kind = rule["type"]
        if not isinstance(value, _JSON_TYPES[kind]) or (kind != "boolean" and isinstance(value, bool)):
            raise McpError(f"{key} must be of type {kind}.")
        if "enum" in rule and value not in rule["enum"]:
            raise McpError(f"{key} must be one of: {', '.join(map(str, rule['enum']))}")
        if "minimum" in rule and not rule["minimum"] <= value <= rule["maximum"]:
            raise McpError(f"{key} must be between {rule['minimum']} and {rule['maximum']}.")
        if len(str(value)) > rule.get("maxLength", 500):
            raise McpError(f"{key} is too long.")
    missing = [key for key in tool.required if checked.get(key) in (None, "")]
    if missing:
        raise McpError(f"Missing arguments: {', '.join(missing)}")
    return checked


def execute_mcp_tool(name: str, arguments: Any, principal: Principal) -> dict[str, Any]:
    tool = _TOOLS.get(name)
    if tool is None:
        raise McpError(f"Unknown tool: {name}")
    return tool.run(_check_arguments(tool, arguments), principal)


# -- resources and prompts -----------------------------------------------------------

_JSON = "application/json"

MCP_STATIC_RESOURCES: list[dict[str, Any]] = [
    {"uri": "panelcraft://tenants", "name": "Organizations", "description": "Organizations and their defaults.", "mimeType": _JSON},
    {"uri": "panelcraft://projects", "name": "Projects", "description": "All projects you can access.", "mimeType": _JSON},
    {"uri": "panelcraft://macros", "name": "Circuit macros", "description": "Standard modules and company EPLAN macros.", "mimeType": _JSON},
]

# Last part of the URI -> (name, description, MIME type, export format)
_PROJECT_RESOURCES: dict[str, tuple[str, str, str, Optional[str]]] = {
    "design": ("Design summary", "Calculated design of a project.", _JSON, None),
    "eplan.aml": ("AutomationML", "CAEX 2.15 file for the exchange with EPLAN.", "application/xml", "eplan_aml"),
    "plcopen.xml": ("PLCopen XML", "IEC 61131-3 project in PLCopen TC6 format.", "application/xml", "plcopen_xml"),
    "main.st": ("Structured Text", "PLC program frame of the project.", "text/plain", "plc_st"),
}
MCP_RESOURCE_TEMPLATES: list[dict[str, Any]] = [
    {"uriTemplate": f"panelcraft://projects/{{project_id}}/{part}", "name": name, "description": description, "mimeType": mime}
    for part, (name, description, mime, _) in _PROJECT_RESOURCES.items()
]


def read_mcp_resource(uri: str, principal: Principal) -> dict[str, Any]:
    def as_json(value: Any) -> dict[str, Any]:
        return {"uri": uri, "mimeType": _JSON, "text": json.dumps(value, ensure_ascii=False, indent=2)}

    if uri == "panelcraft://tenants":
        return as_json(_list_tenants({}, principal)["tenants"])
    if uri == "panelcraft://projects":
        return as_json(_list_projects({}, principal))
    if uri == "panelcraft://macros":
        return as_json({
            "standard_macros": [m.model_dump() for m in STANDARD_MACROS],
            "company_custom_macros": [m.model_dump() for m in list_custom_macros(tenant_id=principal.home_tenant_id)],
        })
    prefix = "panelcraft://projects/"
    project_id, _, part = uri.removeprefix(prefix).partition("/") if uri.startswith(prefix) else ("", "", "")
    if part not in _PROJECT_RESOURCES:
        raise McpError(f"Unknown resource: {uri}")
    _, _, mime, fmt = _PROJECT_RESOURCES[part]
    args = {"project_id": project_id}
    if fmt is None:
        return as_json(_design_summary(args, principal))
    return {"uri": uri, "mimeType": mime, "text": _export({**args, "format": fmt}, principal)["content"]}


def _argument(name: str, description: str, required: bool = True) -> dict[str, Any]:
    return {"name": name, "description": description, "required": required}


MCP_PROMPTS: list[dict[str, Any]] = [
    {
        "name": "design_panel_from_rfp",
        "description": "Create a panel from an RFP, resolve the findings and export the documents.",
        "arguments": [_argument("rfp_text", "Text of the RFP."), _argument("target_standard", "IEC 60204-1, KS C IEC 60364 or UL 508A.", False)],
    },
    {
        "name": "audit_panel_compliance",
        "description": "Review a project against the applicable standards.",
        "arguments": [_argument("project_id", "Project id, e.g. PRJ-BAT01.")],
    },
    {
        "name": "compare_vendor_quotes",
        "description": "Compare cost and lead time of several vendors for one project.",
        "arguments": [_argument("project_id", "Project id, e.g. PRJ-BAT01.")],
    },
]


def get_mcp_prompt(name: str, arguments: Args) -> dict[str, Any]:
    prompt = next((p for p in MCP_PROMPTS if p["name"] == name), None)
    if prompt is None:
        raise McpError(f"Unknown prompt: {name}")
    missing = [a["name"] for a in prompt["arguments"] if a["required"] and not arguments.get(a["name"])]
    if missing:
        raise McpError(f"Missing arguments: {', '.join(missing)}")
    project_id = arguments.get("project_id", "")
    texts = {
        "design_panel_from_rfp": (
            f"Design an industrial control panel according to {arguments.get('target_standard') or 'IEC 60204-1'}.\n"
            "1. Call `create_project_from_rfp` with the RFP below and show me every assumed value.\n"
            "2. Call `run_engineering_verification` and propose a fix for each ERROR.\n"
            "3. Summarize the power supply, short circuit, cooling, PLC I/O, parts that are not selected and the BOM total.\n"
            f"4. Call `export_engineering_artifact` for `eplan_aml` and `fat_md`.\n\nRFP:\n{arguments.get('rfp_text', '')}"
        ),
        "audit_panel_compliance": (
            f"Review the electrical design and the safety circuit of project `{project_id}`.\n"
            "1. Call `get_panel_design_summary` and `run_engineering_verification`.\n"
            "2. Check the breaking capacity and selectivity of the breakers.\n"
            "3. Check the enclosure temperature and the cooling.\n"
            "4. List the corrective actions by priority, each with the standard it refers to."
        ),
        "compare_vendor_quotes": (
            f"Compare LS Electric, Schneider Electric, Siemens and ABB for project `{project_id}`.\n"
            "`switch_panel_vendor_or_standard` saves each change, so note the current vendor first and restore it at the end.\n"
            "Show BOM total, longest lead time, lowest breaking capacity and parts that are not selected in one table."
        ),
    }
    return {
        "description": prompt["description"],
        "messages": [{"role": "user", "content": {"type": "text", "text": texts[name]}}],
    }


# -- JSON-RPC ------------------------------------------------------------------------


def _error(request_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def _initialize(params: Args) -> dict[str, Any]:
    requested = params.get("protocolVersion")
    return {
        "protocolVersion": requested if requested in SUPPORTED_VERSIONS else MCP_PROTOCOL_VERSION,
        "capabilities": {
            "tools": {"listChanged": False},
            "resources": {"subscribe": False, "listChanged": False},
            "prompts": {"listChanged": False},
        },
        "serverInfo": {"name": "panelcraft-ai-mcp", "title": "PanelCraft AI", "version": get_app_version()},
        "instructions": (
            "Control panel engineering: sizing, short circuit, enclosure temperature, BOM, PLC I/O, mounting plate and exports. "
            "Results are calculated with fixed rules and need the review of a qualified engineer."
        ),
    }


def _call_tool(params: Args, principal: Principal) -> dict[str, Any]:
    """A failed tool is a normal result with isError, so that the model can read the reason."""
    name = str(params.get("name", ""))
    try:
        result = execute_mcp_tool(name, params.get("arguments") or {}, principal)
    except ValidationError as exc:
        first = exc.errors()[0]
        message = f"{'.'.join(map(str, first['loc']))}: {first['msg']}"
    except (McpError, HTTPException, SpecNotUnderstoodError, UnknownFormatError, ConflictError, TooManyLoadsError) as exc:
        message = str(exc)
    except Exception:
        reference = uuid.uuid4().hex[:12]
        logger.exception("MCP tool %s failed [%s]", name, reference)
        message = f"Unexpected server error. Reference: {reference}"
    else:
        text = json.dumps(result, ensure_ascii=False, indent=2)
        return {"content": [{"type": "text", "text": text}], "structuredContent": result, "isError": False}
    return {"content": [{"type": "text", "text": f"Tool '{name}' failed: {message}"}], "isError": True}


def _handle_request(payload: Any, principal: Principal) -> Optional[dict[str, Any]]:
    if not isinstance(payload, dict) or payload.get("jsonrpc") != "2.0" or not isinstance(payload.get("method"), str):
        return _error(None, -32600, "Invalid request: expected a JSON-RPC 2.0 object.")
    if "id" not in payload:  # a notification never gets an answer
        return None
    request_id, method, params = payload["id"], payload["method"], payload.get("params") or {}
    if not isinstance(params, dict):
        return _error(request_id, -32602, "params must be an object.")
    methods: dict[str, Callable[[], dict[str, Any]]] = {
        "initialize": lambda: _initialize(params),
        "ping": lambda: {},
        "tools/list": lambda: {"tools": MCP_TOOLS},
        "tools/call": lambda: _call_tool(params, principal),
        "resources/list": lambda: {"resources": MCP_STATIC_RESOURCES},
        "resources/templates/list": lambda: {"resourceTemplates": MCP_RESOURCE_TEMPLATES},
        "resources/read": lambda: {"contents": [read_mcp_resource(str(params.get("uri", "")), principal)]},
        "prompts/list": lambda: {"prompts": MCP_PROMPTS},
        "prompts/get": lambda: get_mcp_prompt(str(params.get("name", "")), params.get("arguments") or {}),
    }
    if method not in methods:
        return _error(request_id, -32601, f"Method not found: {method}")
    try:
        return {"jsonrpc": "2.0", "id": request_id, "result": methods[method]()}
    except (McpError, HTTPException) as exc:
        return _error(request_id, -32602, str(exc))
    except Exception:
        reference = uuid.uuid4().hex[:12]
        logger.exception("MCP method %s failed [%s]", method, reference)
        return _error(request_id, -32603, f"Unexpected server error. Reference: {reference}")


def handle_mcp_message(payload: Any, principal: Principal) -> Any:
    """Answer one message or a batch. Returns None when there is nothing to answer."""
    if not isinstance(payload, list):
        return _handle_request(payload, principal)
    if not 0 < len(payload) <= MAX_BATCH:
        return _error(None, -32600, f"A batch must contain 1 to {MAX_BATCH} messages.")
    answers = [answer for message in payload if (answer := _handle_request(message, principal)) is not None]
    return answers or None


def get_mcp_server_metadata(base_url: str = "http://localhost:8000") -> dict[str, Any]:
    """Server description and client configuration examples for the settings page."""
    endpoint = f"{base_url.rstrip('/')}/mcp"
    return {
        "name": "panelcraft-ai-mcp",
        "version": get_app_version(),
        "protocol_version": MCP_PROTOCOL_VERSION,
        "transports": {"streamable_http": endpoint, "stdio_command": ["python3", "-m", "backend.mcp_server"]},
        "tools_count": len(MCP_TOOLS),
        "resources_count": len(MCP_STATIC_RESOURCES) + len(MCP_RESOURCE_TEMPLATES),
        "prompts_count": len(MCP_PROMPTS),
        "tools": MCP_TOOLS,
        "resources": MCP_STATIC_RESOURCES,
        "resource_templates": MCP_RESOURCE_TEMPLATES,
        "prompts": MCP_PROMPTS,
        "client_configs": {
            "claude_desktop_stdio": {
                "mcpServers": {
                    "panelcraft-ai": {"command": "python3", "args": ["-m", "backend.mcp_server"], "cwd": "/path/to/panelcraft-ai"}
                }
            },
            "streamable_http": {
                "mcpServers": {"panelcraft-ai": {"url": endpoint, "headers": {"Authorization": "Bearer <ACCESS_TOKEN>"}}}
            },
        },
    }


# -- stdio transport -------------------------------------------------------------------


def run_stdio_server() -> None:
    """One JSON message per line. Only protocol messages go to stdout; the log goes to stderr."""
    logging.basicConfig(stream=sys.stderr, level=logging.WARNING)
    for stream in (sys.stdin, sys.stdout):  # Windows would otherwise use its legacy code page
        stream.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    init_db()
    for line in sys.stdin:
        if not line.strip():
            continue
        try:
            answer = handle_mcp_message(json.loads(line), LOCAL_PRINCIPAL)
        except ValueError:
            answer = _error(None, -32700, "Parse error: invalid JSON.")
        if answer is not None:
            print(json.dumps(answer, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    run_stdio_server()
