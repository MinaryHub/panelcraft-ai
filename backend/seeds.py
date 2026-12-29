"""Demo organizations, projects and accounts for local evaluation.

Never created on a server that requires sign-in (see ``config.seed_demo_data``): the passwords below
are public. ``is_demo_credential`` lets the login endpoint refuse them there as well, in case an
older database already contains the accounts.
"""

from __future__ import annotations

from backend.models import LoadUnit, Project, ProjectSettings, TenantOrg

# (email, password, full name, role, organization)
DEMO_ACCOUNTS: list[tuple[str, str, str, str, str]] = [
    ("admin@panelcraft.ai", "admin1234", "Alex Kim (Admin)", "admin", "TENANT-KBAT"),
    ("reviewer@panelcraft.ai", "review1234", "Sarah Park (Lead Reviewer)", "reviewer", "TENANT-KBAT"),
    ("designer@panelcraft.ai", "design1234", "J. Lee (Control Designer)", "designer", "TENANT-KBAT"),
    ("viewer@panelcraft.ai", "view1234", "M. Choi (Client Viewer)", "viewer", "TENANT-KBAT"),
]


def is_demo_credential(email: str, password: str) -> bool:
    return any(email.strip().lower() == e and password == p for e, p, *_ in DEMO_ACCOUNTS)


def demo_tenants() -> list[TenantOrg]:
    return [
        TenantOrg(
            id="TENANT-KBAT",
            name="K-Battery Automation",
            industry="EV Battery & FA Equipment OEM",
            titleblock_company="K-BATTERY AUTOMATION CO., LTD.",
            default_standard="IEC 60204-1",
            default_vendor="LS Electric",
            default_plc="Mitsubishi Electric",
        ),
        TenantOrg(
            id="TENANT-HSEMI",
            name="H-Semicon Systems",
            industry="Semiconductor Wet Process OEM",
            titleblock_company="H-SEMICON SYSTEMS INC.",
            default_standard="IEC 60204-1",
            default_vendor="Schneider Electric",
            default_plc="Siemens",
        ),
        TenantOrg(
            id="TENANT-USLOG",
            name="Apex Robotics & Logistics",
            industry="Global Smart Logistics & Robotics (UL 508A)",
            titleblock_company="APEX ROBOTICS & LOGISTICS LLC",
            default_standard="UL 508A",
            default_vendor="ABB",
            default_plc="Rockwell Automation",
        ),
    ]


def demo_projects() -> list[Project]:
    return [
        Project(
            id="PRJ-BAT01",
            tenant_id="TENANT-KBAT",
            name="EV Battery Module Transfer Main Panel",
            client="K-Battery Tech (Plant 2)",
            description="4x 1.5kW VFD conveyors, 2x 750W lift servos, 12x pneumatic clamps, 18x sensors, PLd redundant E-Stop",
            settings=ProjectSettings(
                standard_profile="IEC 60204-1",
                power_system="3P_380V_60Hz",
                preferred_vendor="LS Electric",
                plc_vendor="Mitsubishi Electric",
                io_spare_ratio=0.20,
                ambient_temp_c=35.0,
                max_internal_temp_c=45.0,
            ),
            loads=[
                LoadUnit(id="l1", tag="CONV_MAIN", name="Main Conveyor VFD Motor", load_type="motor_inv", power_kw=1.5, quantity=4, voltage=380, phases=3, cable_length_m=22.0, has_emi_filter=True),
                LoadUnit(id="l2", tag="LIFT_SRV", name="Vertical Lift AC Servo Axis", load_type="servo", power_kw=0.75, quantity=2, voltage=220, phases=1, cable_length_m=15.0),
                LoadUnit(id="l3", tag="DUST_BLW", name="Dust Collector Blower Motor", load_type="motor_dol", power_kw=2.2, quantity=1, voltage=380, phases=3, cable_length_m=18.0),
                LoadUnit(id="l4", tag="CLAMP_SOL", name="Stopper & Clamp Solenoids", load_type="solenoid_group", power_kw=0.0, quantity=12, voltage=24, phases=0, cable_length_m=12.0, has_surge_suppressor=True),
                LoadUnit(id="l5", tag="DET_SEN", name="Pallet Photo/Proximity Sensors", load_type="sensor_group", power_kw=0.0, quantity=18, voltage=24, phases=0, cable_length_m=14.0),
                LoadUnit(id="l6", tag="SAFETY_01", name="Line E-Stop & Safety Door Circuit", load_type="safety_circuit", power_kw=0.0, quantity=3, voltage=24, phases=0, safety_level="PLd"),
            ],
        ),
        Project(
            id="PRJ-SEMI02",
            tenant_id="TENANT-HSEMI",
            name="Wafer Clean & N2 Dry Chamber Panel",
            client="H-Semicon Fab 4",
            description="2x chemical pumps, 2x 4.5kW dry heaters, 3x wafer transfer servos, 16x valves, PLe EMO safety",
            settings=ProjectSettings(
                standard_profile="IEC 60204-1",
                power_system="3P_380V_60Hz",
                preferred_vendor="Schneider Electric",
                plc_vendor="Siemens",
                io_spare_ratio=0.25,
                ambient_temp_c=30.0,
                max_internal_temp_c=42.0,
            ),
            loads=[
                LoadUnit(id="s1", tag="PUMP_CIRC", name="Chemical Circulation VFD Pump", load_type="motor_inv", power_kw=2.2, quantity=2, voltage=380, phases=3, cable_length_m=16.0, has_emi_filter=True),
                LoadUnit(id="s2", tag="DRY_HTR", name="Chamber N2 Dry Heater Zone", load_type="heater", power_kw=4.5, quantity=2, voltage=380, phases=3, cable_length_m=12.0, power_factor=1.0, efficiency=1.0),
                LoadUnit(id="s3", tag="ROBOT_SRV", name="Wafer Handling Servo Axis", load_type="servo", power_kw=0.4, quantity=3, voltage=220, phases=1, cable_length_m=10.0),
                LoadUnit(id="s4", tag="VALVE_GRP", name="Diaphragm Valve Manifold", load_type="solenoid_group", quantity=16, voltage=24, phases=0, has_surge_suppressor=False),
                LoadUnit(id="s5", tag="PROC_SEN", name="Level / Flow / Door Sensors", load_type="sensor_group", quantity=20, voltage=24, phases=0),
                LoadUnit(id="s6", tag="SAFETY_01", name="Redundant EMO Safety Circuit", load_type="safety_circuit", quantity=2, voltage=24, phases=0, safety_level="PLe"),
            ],
        ),
        Project(
            id="PRJ-USLOG03",
            tenant_id="TENANT-USLOG",
            name="North America Palletizer Cell (UL 508A)",
            client="Midwest Fulfillment Hub #7",
            description="3P 480V UL 508A control cabinet with ABB drives, Rockwell ControlLogix 5580, 3x gantry axes, PLe safety",
            settings=ProjectSettings(
                standard_profile="UL 508A",
                document_language="en",
                power_system="3P_480V_60Hz",
                preferred_vendor="ABB",
                plc_vendor="Rockwell Automation",
                supply_transformer_kva=150.0,
                io_spare_ratio=0.20,
                ambient_temp_c=35.0,
                max_internal_temp_c=45.0,
            ),
            loads=[
                LoadUnit(id="a1", tag="INFEED_VFD", name="High-Speed Infeed Conveyor", load_type="motor_inv", power_kw=2.2, quantity=3, voltage=480, phases=3, cable_length_m=24.0, has_emi_filter=True),
                LoadUnit(id="a2", tag="GANTRY_AX", name="3-Axis Palletizer Gantry", load_type="motor_inv", power_kw=1.5, quantity=3, voltage=480, phases=3, cable_length_m=18.0, has_emi_filter=True),
                LoadUnit(id="a3", tag="VAC_BLW", name="Vacuum Gripper Blower", load_type="motor_dol", power_kw=3.7, quantity=1, voltage=480, phases=3, cable_length_m=15.0),
                LoadUnit(id="a4", tag="GRIP_SOL", name="Gripper & Diverter Valves", load_type="solenoid_group", quantity=10, voltage=24, phases=0, has_surge_suppressor=True),
                LoadUnit(id="a5", tag="CELL_SEN", name="Photoeye & Area Scanner I/O", load_type="sensor_group", quantity=16, voltage=24, phases=0),
                LoadUnit(id="a6", tag="SAFETY_01", name="UL 508A Safety Curtain & E-Stop", load_type="safety_circuit", quantity=3, voltage=24, phases=0, safety_level="PLe"),
            ],
        ),
    ]


def starter_project(tenant: TenantOrg, project_id: str) -> Project:
    """First project of a new organization, using its default standard and vendors."""
    is_ul = tenant.default_standard == "UL 508A"
    line_voltage = 480 if is_ul else 380
    return Project(
        id=project_id,
        tenant_id=tenant.id,
        name=f"{tenant.name} Starter Control Panel",
        client=tenant.name,
        settings=ProjectSettings(
            standard_profile=tenant.default_standard,
            power_system="3P_480V_60Hz" if is_ul else "3P_380V_60Hz",
            document_language="en" if is_ul else "ko",
            preferred_vendor=tenant.default_vendor,
            plc_vendor=tenant.default_plc,
        ),
        loads=[
            LoadUnit(id="st1", tag="CONV_01", name="Main Transfer Conveyor VFD", load_type="motor_inv", power_kw=1.5, quantity=2, voltage=line_voltage, phases=3),
            LoadUnit(id="st2", tag="SRV_01", name="Handling Servo Axis", load_type="servo", power_kw=0.75, quantity=2, voltage=220, phases=1),
            LoadUnit(id="st3", tag="SOL_01", name="Pneumatic Actuator Valves", load_type="solenoid_group", quantity=8, voltage=24, phases=0),
            LoadUnit(id="st4", tag="SAFETY_01", name="Line E-Stop Safety Circuit", load_type="safety_circuit", quantity=2, voltage=24, phases=0, safety_level="PLd"),
        ],
    )
