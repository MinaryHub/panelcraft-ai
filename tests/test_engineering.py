"""Regression tests for properties a real panel depends on: nothing undersized, no duplicate tags or addresses,
no silently invented input, and exports that agree with each other."""

from __future__ import annotations

import re
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, get_args

from backend.catalog import BREAKERS_3P, CONTACTORS, DRIVES, OVERLOAD_RELAYS, PLC_CATALOG, allowable_ampacity, max_available, select_breaker, select_contactor, select_overload_relay
from backend.engine.calculator import _compute_iec60890_thermal
from backend.engine.copilot import generate_interlock_code, parse_nl_spec
from backend.engine.placement import ENCLOSURES, bay_joints, breaker_outline, plate_size
from backend.exporters import export_plc_st, export_plcopen_xml
from backend.importers import ImportFileError, parse_catalog_file, parse_kw, parse_loads_file, parse_safety_level
from backend.main import compute_full_design
from backend.models import CopilotParseRequest, LoadUnit, PlcVendor, Project, ProjectSettings, VendorProfile

ROOT = Path(__file__).resolve().parent.parent
POWER = ("motor_inv", "motor_dol", "servo", "heater")


def load(tag: str, load_type: str, kw: float = 0.0, qty: int = 1, **over: Any) -> LoadUnit:
    dc = load_type not in POWER
    base: dict[str, Any] = {"voltage": 24, "phases": 0} if dc else {"voltage": 380, "phases": 3}
    if load_type == "servo":
        base = {"voltage": 220, "phases": 1}
    return LoadUnit(id=tag, tag=tag, name=f"{tag} 부하", load_type=load_type, power_kw=kw, quantity=qty, **{**base, **over})  # type: ignore[arg-type]


SAFETY = load("SAFETY_01", "safety_circuit", safety_level="PLd")


def design(*loads: LoadUnit, **settings: Any) -> Any:
    return compute_full_design(Project(id="P-T", name="시험 제어반", settings=ProjectSettings(**settings), loads=list(loads)), [], [])


def rules(d: Any, severity: str) -> set[str]:
    return {r.rule_id for r in d.rule_checks if r.severity == severity}


class CatalogTest(unittest.TestCase):
    """Spot checks against the manufacturers' catalogues; the numbers used to be generated from a pattern."""

    def test_part_numbers_and_ratings(self) -> None:
        breakers = {(v, b.part_number): b.rated_a for v, rows in BREAKERS_3P.items() for b in rows}
        contactors = {(c.vendor, c.part_number): c.rated_a for rows in CONTACTORS.values() for c in rows}
        drives = {(d.vendor, d.part_number): d.rated_kw for rows in DRIVES.values() for d in rows}
        for table, vendor, part, rating in (
            (breakers, "LS Electric", "ABS53c/50", 50), (breakers, "Schneider Electric", "C16F3TM125", 125),
            (breakers, "Siemens", "3VA1112-4ED32-0AA0", 125), (breakers, "Mitsubishi Electric", "NF400-SW 3P 400A", 400),
            (breakers, "Fuji Electric", "BW250JAG-3P250", 250), (contactors, "Siemens", "3RT2046-1NB30", 95),
            (contactors, "Mitsubishi Electric", "SD-T50 DC24V", 48), (contactors, "Omron", "J7KN-40 24D", 40),
            (drives, "LS Electric", "LSLV0220G100-4EOFN", 22), (drives, "LS Electric", "L7NHA075U", 7.5),
            (drives, "Siemens", "6SL3210-1KE26-0UF1", 22), (drives, "ABB", "ACS380-040S-17A0-4", 5.5),
            (drives, "Schneider Electric", "ATV320D15N4B", 15), (drives, "Omron", "R88D-1SN08H-ECT", 0.75),
        ):
            self.assertEqual(table.get((vendor, part)), rating, part)

    def test_one_part_number_has_one_rating(self) -> None:
        rows = [{(b.part_number, b.rated_a) for t in BREAKERS_3P.values() for b in t}, {(c.part_number, c.rated_a) for t in CONTACTORS.values() for c in t}]
        rows.append({(d.part_number, d.rated_kw) for t in DRIVES.values() for d in t})
        for table in rows:
            self.assertEqual(len({part for part, _ in table}), len(table))
        for table in (*BREAKERS_3P.values(), *CONTACTORS.values()):
            ratings = [x.rated_a for x in table]
            self.assertEqual(ratings, sorted(set(ratings)))  # the first match must be the smallest

    def test_part_numbers_that_do_not_exist_are_gone(self) -> None:
        parts = [x.part_number for t in (BREAKERS_3P, CONTACTORS, DRIVES) for rows in t.values() for x in rows]
        parts += [i.part_number for modules in PLC_CATALOG.values() for i in modules.values()]
        wrong = re.compile(r"LV4296|^S-T|OM-MCCB|J7KC|NF400-SV|NF63-SV|C250F|C400F|L7NHB|ATV320U0\d{3}|SC-N|CX2100|NX-PA9001|NX-AD4608|R88D-1SN20H|MX2-A40\d{3}-E$")
        self.assertEqual([p for p in parts if wrong.search(p)], [])

    def test_breaking_capacity_follows_the_voltage(self) -> None:
        for vendor, req_a, volts, icu in (
            ("LS Electric", 25, 220, 35), ("LS Electric", 25, 380, 22), ("LS Electric", 25, 440, 18), ("LS Electric", 25, 480, 10),
            ("Siemens", 90, 480, 7), ("Mitsubishi Electric", 300, 440, 42), ("Schneider Electric", 390, 220, 40), ("ABB", 200, 440, 25),
            ("Fuji Electric", 40, 480, 8), ("LS Electric", 25, 690, 0),
        ):
            breaker = select_breaker(vendor, req_a, volts)
            assert breaker is not None
            self.assertEqual(breaker.icu_ka, icu, f"{vendor} {req_a}A {volts}V")
        for rows in BREAKERS_3P.values():
            for b in rows:
                values = [ka for _, ka in b.icu_by_voltage]
                self.assertEqual(values, sorted(values, reverse=True), b.part_number)
        by_system = {s: design(load("M", "motor_dol", 5.5, voltage=v), SAFETY, power_system=s) for s, v in (("3P_380V_60Hz", 380), ("3P_480V_60Hz", 480))}
        self.assertEqual({s: d.power_summary.main_breaker_icu_ka for s, d in by_system.items()}, {"3P_380V_60Hz": 22, "3P_480V_60Hz": 10})
        self.assertEqual(by_system["3P_480V_60Hz"].load_calculations[0].breaker_icu_ka, 10)

    def test_beyond_the_manufacturers_range_nothing_is_selected(self) -> None:
        for vendor, load_type, kw in (
            ("Omron", "motor_inv", 18.5), ("Schneider Electric", "motor_inv", 18.5), ("LS Electric", "motor_inv", 30), ("ABB", "servo", 0.4),
            ("Schneider Electric", "servo", 2.0), ("Siemens", "servo", 3.0), ("Omron", "motor_dol", 22), ("Mitsubishi Electric", "motor_dol", 55),
        ):
            d = design(load("X", load_type, kw), SAFETY, preferred_vendor=vendor)
            self.assertIn("X", {i.tag for i in d.power_summary.selection_issues}, f"{vendor} {load_type} {kw}kW")
            self.assertIn("ERC-007", rules(d, "ERROR"))
        self.assertEqual(max_available("SERVO", "ABB", "servo"), 0)
        d = design(load("X", "servo", 0.4), SAFETY, preferred_vendor="ABB")
        self.assertIn("형번을 확인한 ABB", d.power_summary.selection_issues[0].message)

    def test_plc_without_power_supply_module(self) -> None:
        for plc, parts in (("Beckhoff", {"CX5240-0175"}), ("Omron", {"NX102-1000"}), ("LS Electric", {"XGP-ACF2", "XGI-CPUUN"})):
            d = design(load("M", "motor_inv", 2.2), SAFETY, plc_vendor=plc)
            self.assertEqual({m.part_number for m in d.plc_modules if m.module_type in ("PSU", "CPU")}, parts)
            self.assertEqual([m.slot for m in d.plc_modules], list(range(len(d.plc_modules))))
            self.assertEqual(any(b.category == "PLC (PSU)" for b in d.bom), plc == "LS Electric")
            self.assertEqual(PLC_CATALOG[plc]["CPU"].dc24v_a > 0.8, plc != "LS Electric")

    def test_overload_relay_covers_the_setting(self) -> None:
        self.assertLessEqual(set(OVERLOAD_RELAYS), {c.part_number for rows in CONTACTORS.values() for c in rows})
        gaps: set[str] = set()
        for vendor in CONTACTORS:
            for setting in (0.2, 0.3, 0.8, 1.05, 2, 3.4, 4.8, 7, 9.5, 12, 14.7, 18, 21.7, 28, 37, 44, 55, 69, 71, 88, 104, 126):
                contactor = select_contactor(vendor, setting * 1.15)
                relay = contactor and select_overload_relay(contactor, setting)
                if relay:
                    self.assertTrue(relay.min_a <= setting <= relay.max_a, f"{relay} {setting}")
                elif contactor:
                    gaps.add(f"{contactor.part_number} {setting:g}")
        # No relay is guessed where the manufacturers' tables leave a gap
        self.assertEqual(gaps, {"LC1D150BD 71", "3RT1055-6NB36 88", "3RT1055-6NB36 104", "3RT1055-6NB36 126", "AF09-30-10-11 0.8", "J7KN-32 24D 18", "J7KN-32 24D 21.7"})

        def relay_lines(*loads: LoadUnit, vendor: str) -> list[Any]:
            return [b for b in design(*loads, SAFETY, preferred_vendor=vendor).bom if b.category == "열동계전기 (THR)"]

        (line,) = relay_lines(load("A", "motor_dol", 2.2), load("B", "motor_dol", 2.0, 2), vendor="Schneider Electric")
        self.assertEqual((line.part_number, line.quantity), ("LRD10", 3))
        self.assertRegex(line.spec, r"4~6A · 설정 -F1 4\.\dA, -F2\.\.F3 4\.\dA$")
        (line,) = relay_lines(load("A", "motor_dol", 37), vendor="Schneider Electric")
        self.assertRegex(line.part_number, r"^TeSys LRD \(설정 7\d\.\dA\)$")

    def test_parts_corrected_from_the_makers_pages(self) -> None:
        motor, valve = load("M", "motor_dol", 2.2), load("Y", "solenoid_group", qty=4, has_surge_suppressor=True)
        for vendor, relay in (("ABB", "Sentry SSR10 (24VDC)"), ("Schneider Electric", "XPSUAF13AP"), ("Siemens", "3SK1111-1AB30"), ("Omron", "G9SE-201 DC24")):
            d = design(motor, valve, SAFETY, preferred_vendor=vendor)
            parts = {b.category: b for b in d.bom}
            self.assertEqual(parts["안전 릴레이"].part_number, relay)
            self.assertEqual(parts["서지 보호기 (SPD)"].part_number, "VAL-MS 320/3+0")
            self.assertEqual(parts["서지 억제기"].manufacturer, "-")  # PLC-RSC-… is a relay module, not a suppressor
            self.assertEqual({b.manufacturer for b in d.bom if b.unit == "M"}, {"-"})
        d = design(load("H", "heater", 1.5, voltage=220, phases=1), SAFETY, power_system="1P_220V_60Hz")
        self.assertIn("VAL-MS 320/1+1", {b.part_number for b in d.bom})
        self.assertIn("VAL-MS 320/1+1", {c.part_number for c in d.panel_layout.components})
        self.assertIn("1-Phase Surge Protector VAL-MS 320/1+1", d.schematic_sheets[0].svg)

    def test_enclosures_are_sold_in_this_size(self) -> None:
        self.assertEqual(
            [(e.part_number, e.w_mm // e.bays, e.h_mm, e.d_mm) for e in ENCLOSURES],
            [("Rittal AX 1281.000", 800, 1200, 400), ("Rittal VX 8005.000", 1000, 2000, 500), *[("Rittal VX 8806.000", 800, 2000, 600)] * 3],
        )
        d = design(load("CONV", "motor_inv", 2.2, 10), load("HTR", "heater", 6, 6), SAFETY)
        bays = next(e.bays for e in ENCLOSURES if e.w_mm == d.panel_layout.enclosure_w_mm)
        box = next(b for b in d.bom if b.category == "제어반 외함")
        self.assertGreater(bays, 1)
        self.assertEqual((box.quantity, d.power_summary.enclosure_part), (bays, f"Rittal VX 8806.000 × {bays}"))
        joints = bay_joints(plate_size(d.panel_layout.enclosure_w_mm, 2000)[0])
        self.assertEqual(joints, [750.0 + 800 * k for k in range(bays - 1)])
        for c in d.panel_layout.components:
            if c.zone != "TERMINAL":
                self.assertFalse([j for j in joints if c.x_mm < j + 50 and c.x_mm + c.w_mm > j - 50], c.tag)
        self.assertNotIn("LAY-005", rules(d, "ERROR"))
        moved = Project(id="P-T", name="시험 제어반", loads=[load("CONV", "motor_inv", 2.2, 10), load("HTR", "heater", 6, 6), SAFETY], layout_overrides={"-Q0": {"x_mm": 700, "y_mm": 70}})
        self.assertIn("LAY-005", rules(compute_full_design(moved, [], []), "ERROR"))

    def test_cooling_unit_output_follows_the_ambient_temperature(self) -> None:
        def cooling(heat_w: float, ambient: float) -> Any:
            analysis, _, parts = _compute_iec60890_thermal(800, 1200, 400, "freestanding_all_open", ambient, 45.0, heat_w)
            return analysis.cooling_mode, parts[0][2], parts[0][4], analysis.recommended_cooling_capacity_w

        self.assertEqual(cooling(900, 35), ("PANEL_AC", "SK 3484.800", 1, 920))
        self.assertEqual(cooling(900, 50), ("PANEL_AC", "SK 3487.930", 1, 1700))
        self.assertEqual(cooling(3000, 35), ("PANEL_AC", "SK 3487.930", 2, 5200))
        self.assertEqual(cooling(450, 35)[:2], ("FILTER_FAN", "SK 3241.700"))

    def test_coolers_and_fans_have_a_supply_circuit(self) -> None:
        for system in ("3P_380V_60Hz", "3P_480V_60Hz", "3P_220V_60Hz", "1P_220V_60Hz"):
            for ambient, qty in ((30, 1), (30, 3), (40, 1), (40, 6), (48, 12)):
                volts = 220 if "220" in system else 380
                one = load("M", "motor_inv", 1.5 if system.startswith("1P") else 5.5, qty, voltage=volts, phases=1 if system.startswith("1P") else 3)
                d = design(one, SAFETY, power_system=system, ambient_temp_c=ambient)
                s, thermal = d.power_summary, d.power_summary.thermal_analysis
                coolers = [c for c in s.supply_circuits if c.field]
                with self.subTest(system=system, ambient=ambient, qty=qty, mode=thermal.cooling_mode):
                    self.assertEqual(len(coolers), 0 if thermal.cooling_mode == "NATURAL" else thermal.cooling_unit_count)
                    on_plate = {c.tag for c in d.panel_layout.components}
                    in_bom = {tag: b for b in d.bom for tag in b.iec_tags}
                    if s.transformer_part:
                        load_va = sum(c.current_a * c.voltage_v for c in s.supply_circuits if c.source_tag == "-T1")
                        self.assertGreaterEqual(s.transformer_kva * 1000, load_va * 1.25)
                    for c in s.supply_circuits:
                        self.assertIn(c.breaker_tag, on_plate)
                        self.assertGreater(c.breaker_rating_a, c.current_a)
                        self.assertGreaterEqual(allowable_ampacity(c.wire_sq, ambient), c.breaker_rating_a)
                    for c in coolers:
                        self.assertEqual((c.source_tag, c.voltage_v), ("-T1" if s.transformer_part else "-Q0", 220))
                        self.assertEqual(sum(t.to_device == c.device_tag for t in d.terminals), 3)
                        self.assertIn(c.device_tag.rstrip("0123456789"), d.schematic_sheets[0].svg)
                    if coolers:
                        self.assertIn(coolers[0].breaker_part, {b.part_number for b in in_bom.values()})

    def test_plc_racks_hold_every_module_and_have_a_supply(self) -> None:
        for vendor in get_args(PlcVendor):
            for points in (4, 60, 400, 900):
                d = design(load("SEN", "sensor_group", qty=points), load("SOL", "solenoid_group", qty=points // 4), plc_vendor=vendor)
                io = [m for m in d.plc_modules if m.channels]
                parts = {b.part_number: b.quantity for b in d.bom if b.category.startswith("PLC")}
                slots = {p: int(p.split("-A")[-1]) - 1 if p.startswith("1756-A") else int(re.sub(r"\D", "", p.split("-")[-1][1:] if p.startswith("XGB") else p)[1 if p.startswith("R") else 0:]) for p in parts if re.match(r"R[36]\d+B$|XGB-|1756-A", p)}
                supplies = [c for c in d.power_summary.supply_circuits if c.breaker_tag.startswith("-Q_A")]
                fits = "DRC-004" not in rules(d, "WARNING")
                with self.subTest(vendor=vendor, modules=len(io)):
                    if vendor in ("Mitsubishi Electric", "LS Electric", "Rockwell Automation") and fits:
                        self.assertGreaterEqual(sum(slots[p] * parts[p] for p in slots), len(io))
                    if fits:
                        self.assertEqual(len(supplies), sum(b.quantity for b in d.bom if b.category == "PLC (PSU)"))
                    digital = sum(m.module_type in ("DI", "DO") for m in io)
                    for part, count in {"Mitsubishi Electric": [("A6CON1", digital)], "LS Electric": [("1473381-1", digital)], "Siemens": [("6ES7592-1AM00-0XB0", len(io))]}.get(vendor, []):
                        self.assertEqual(parts[part], count)

    def test_contactor_coils_load_the_24v_supply(self) -> None:
        small = design(load("M", "motor_dol", 2.2, 6), preferred_vendor="Schneider Electric").power_summary
        large = design(load("M", "motor_dol", 30, 6), preferred_vendor="Schneider Electric").power_summary
        self.assertGreater(large.total_dc24v_current_a, 6 * 22 / 24)  # LC1D80BD: 22 W each
        self.assertGreater(large.smps_capacity_a, small.smps_capacity_a)
        for vendor in get_args(VendorProfile):
            d = design(load("M", "motor_dol", 45), SAFETY, preferred_vendor=vendor)
            for c in d.load_calculations:
                if c.coil_pull_in_a:
                    closing = c.coil_pull_in_a * (len(c.contactor_tags) if c.load_type == "safety_circuit" else 1)
                    self.assertGreaterEqual(d.power_summary.smps_capacity_a or 1e9, closing, vendor)
                    self.assertEqual("ERC-013" in rules(d, "WARNING"), any(x.coil_pull_in_a > (5 if x.load_type == "safety_circuit" else 10) for x in d.load_calculations))

    def test_plc_outputs_drive_coils_through_a_relay(self) -> None:
        d = design(load("PUMP", "motor_dol", 2.2, 2), load("FAN", "motor_dol", 0.75), load("SOL", "solenoid_group", qty=3), load("INV", "motor_inv", 1.5), SAFETY)
        relays = {ch.unit_tag: ch.relay_tag for ch in d.plc_channels if ch.relay_tag}
        self.assertEqual(relays, {"PUMP_01": "-KA1", "PUMP_02": "-KA2", "FAN": "-KA3", "SOL_01": "-KR1", "SOL_02": "-KR2", "SOL_03": "-KR3"})
        on_plate = {c.tag for c in d.panel_layout.components}
        drawn = "".join(s.svg for s in d.schematic_sheets)
        for tag in relays.values():
            self.assertIn(tag, on_plate)
            self.assertIn(f">{tag}<", drawn)
        self.assertEqual(next(b.quantity for b in d.bom if b.category == "릴레이 보드"), 6)

    def test_transformer_carries_uneven_single_phase_loads(self) -> None:
        for loads in ([("H", 7.0, 1)], [("H", 2.0, 3)], [("H", 1.0, 5)], [("H", 2.0, 2)]):
            servo = load("SRV", "servo", 0.4, voltage=220, phases=3)
            for extra in ([], [servo]):
                d = design(*[load(t, "heater", kw, qty, voltage=220, phases=1) for t, kw, qty in loads], *extra)
                s = d.power_summary
                t1 = next(c for c in s.supply_circuits if c.device_tag == "-T1")
                heater = next(c for c in d.load_calculations if c.tag == "H")
                rated_a = s.transformer_kva * 1000 / 220 / (3 ** 0.5 if t1.phases == 3 else 1)
                with self.subTest(loads=loads, three_phase_load=bool(extra)):
                    if extra:
                        self.assertEqual(t1.phases, 3)
                    if t1.phases == 1:
                        self.assertGreaterEqual(rated_a, heater.rated_current_a * heater.quantity)
                    else:
                        per_line = {1: 1.0, 2: 3 ** 0.5, 3: 3 ** 0.5, 5: 7 ** 0.5}[heater.quantity] if heater.quantity != 2 else 3 ** 0.5
                        self.assertGreaterEqual(rated_a, heater.rated_current_a * per_line)

    def test_wires_are_sized_for_the_temperature_in_the_panel(self) -> None:
        d = design(load("H", "heater", 25), load("INV", "motor_inv", 11, 4), ambient_temp_c=25, max_internal_temp_c=50)
        h = next(c for c in d.load_calculations if c.tag == "H")
        self.assertGreaterEqual(allowable_ampacity(h.wire_sq, 50), h.breaker_rating_a)

    def test_breaking_capacity_is_checked_at_the_busbar(self) -> None:
        d = design(load("H", "heater", 5.5), load("INV", "motor_inv", 22), SAFETY, supply_transformer_kva=1000, feeder_length_m=5)
        s = d.power_summary
        self.assertGreater(s.ik3_main_ka, 18)
        self.assertTrue(all(b.ik3_branch_ka == s.ik3_main_ka for b in s.selectivity_checks))
        self.assertIn("-Q_T1", {r.target_tag for r in d.rule_checks if r.rule_id == "ERC-005"})

    def test_parts_without_a_type_name_no_manufacturer(self) -> None:
        d = design(load("M", "motor_dol", 2.2), load("S", "sensor_group", qty=4), SAFETY)
        generic = [b for b in d.bom if b.category.startswith(("서킷 프로텍터", "강압 변압기"))]
        self.assertGreaterEqual(len(generic), 2)
        for b in generic:
            self.assertEqual(b.manufacturer, "-")
            self.assertIn("형번 지정 필요", b.spec)


class SizingTest(unittest.TestCase):
    def test_selected_devices_are_never_smaller_than_the_load(self) -> None:
        rating = {b.part_number: b.rated_a for rows in BREAKERS_3P.values() for b in rows}
        mc_rating = {c.part_number: c.rated_a for rows in CONTACTORS.values() for c in rows}
        drive_kw = {(d.part_number, d.drive_kind): d.rated_kw for rows in DRIVES.values() for d in rows}
        checked = 0
        for vendor in get_args(VendorProfile):
            for load_type in POWER:
                for kw in (0.2, 0.75, 2.2, 5.5, 11, 22, 45, 90):
                    d = design(load("X", load_type, kw), SAFETY, preferred_vendor=vendor)
                    c = next(x for x in d.load_calculations if x.tag == "X")
                    where = f"{vendor} {load_type} {kw}kW"
                    unselected = {i.tag for i in d.power_summary.selection_issues}
                    if "X" in unselected:
                        self.assertIn("ERC-007", rules(d, "ERROR"), where)
                        self.assertIn("미선정", " ".join(b.part_number for b in d.bom), where)
                        continue
                    checked += 1
                    self.assertGreaterEqual(c.breaker_rating_a, c.design_current_a - 0.01, where)
                    self.assertEqual(rating[c.breaker_part], c.breaker_rating_a, where)
                    self.assertGreaterEqual(c.wire_iz_a, c.design_current_a - 0.01, where)
                    if c.contactor_part:
                        self.assertGreaterEqual(mc_rating[c.contactor_part], c.rated_current_a, where)
                    if c.drive_part:
                        kind = "servo" if load_type == "servo" else "inverter"
                        self.assertGreaterEqual(drive_kw[c.drive_part, kind], kw, where)
        self.assertGreater(checked, 80)

    def test_oversized_project_is_an_error_not_a_small_panel(self) -> None:
        d = design(load("BIG", "motor_dol", 250), SAFETY)
        self.assertIn("ERC-007", rules(d, "ERROR"))
        self.assertFalse(any(r.rule_id == "ERC-PASS" for r in d.rule_checks))

    def test_heavier_load_never_gives_a_smaller_main_breaker(self) -> None:
        ratings = [design(load("M", "motor_inv", kw), SAFETY).power_summary.main_breaker_rating_a for kw in (1.5, 5.5, 11, 18.5, 30)]
        self.assertEqual(ratings, sorted(ratings))

    def test_voltage_mismatch_is_reported(self) -> None:
        self.assertIn("INP-003", rules(design(load("M", "motor_inv", 2.2), SAFETY, power_system="3P_440V_60Hz"), "ERROR"))


class ConsistencyTest(unittest.TestCase):
    LOADS = (
        load("CONV", "motor_inv", 2.2, 14), load("펌프", "motor_dol", 1.5, 5), load("HTR", "heater", 6, 9), load("SRV", "servo", 0.75, 4),
        load("Y", "solenoid_group", qty=70), load("B", "sensor_group", qty=90), SAFETY,
    )

    def test_every_device_in_the_bom_is_on_the_plate(self) -> None:
        d = design(*self.LOADS)
        placed = [c.tag for c in d.panel_layout.components]
        self.assertEqual(len(placed), len(set(placed)))
        wanted = {p.tag for p in d.power_summary.plate_devices}
        for c in d.load_calculations:
            wanted |= {*c.breaker_tags, *c.drive_tags, *c.contactor_tags, *c.filter_tags} if c.load_type in POWER else set(c.contactor_tags)
        self.assertGreater(len(wanted), 100)
        missing = wanted - set(placed)
        if missing:  # the largest enclosure may be too small, but then it has to be an error that names them
            issue = next(i for i in d.panel_layout.layout_issues if i.code == "LAY-004")
            self.assertEqual(issue.severity, "ERROR")
            self.assertLessEqual(missing, set(issue.targets))
        self.assertFalse([c.tag for c in d.panel_layout.components if not c.part_number])

    def test_small_panel_places_transformer_filters_and_relays(self) -> None:
        d = design(load("CONV", "motor_inv", 2.2, 2), load("Y", "solenoid_group", qty=8), SAFETY)
        self.assertEqual([], d.panel_layout.layout_issues)
        self.assertLessEqual({"-T1", "-Z1", "-Z2", "-KR1", "-KR8", "-K_SAF1"}, {c.tag for c in d.panel_layout.components})

    def test_breakers_have_the_size_of_the_catalogue(self) -> None:
        for vendor, width in (("LS Electric", 75), ("Schneider Electric", 105), ("Mitsubishi Electric", 90), ("Siemens", 77)):
            d = design(load("P", "motor_dol", 1.5), preferred_vendor=vendor)
            self.assertEqual(width, next(c.w_mm for c in d.panel_layout.components if c.tag == "-Q1"), vendor)
        d = design(load("INV", "motor_inv", 5.5), preferred_vendor="Mitsubishi Electric")
        self.assertEqual((220, 150), next((c.w_mm, c.h_mm) for c in d.panel_layout.components if c.tag == "-U1"))
        # A type that is not in the table takes the largest size of its rating
        self.assertEqual((105.0, 165.0), breaker_outline(100, "own part")[:2])

    def test_small_panel_stays_in_the_small_enclosure(self) -> None:
        d = design(load("A", "motor_dol", 1.5), load("B", "motor_dol", 2.2), power_system="3P_440V_60Hz")
        self.assertEqual("Rittal AX 1281.000", d.power_summary.enclosure_part)
        self.assertNotIn("LAY-004", rules(d, "ERROR"))

    def test_layout_drawing_is_to_scale(self) -> None:
        layout = design(load("SOL_01", "solenoid_group", qty=16), SAFETY).panel_layout
        scale = float(re.search(r'data-scale="([\d.]+)"', layout.svg).group(1))
        drawn = re.findall(r'data-device="([^"]+)"[^>]*data-w-mm="([\d.]+)" data-h-mm="([\d.]+)">.*?<rect x="0" y="0" width="([\d.]+)" height="([\d.]+)"', layout.svg)
        self.assertEqual(len(drawn), len(layout.components))
        for tag, w_mm, h_mm, w_px, h_px in drawn:
            self.assertAlmostEqual(float(w_mm) * scale, float(w_px), delta=0.1, msg=tag)
            self.assertAlmostEqual(float(h_mm) * scale, float(h_px), delta=0.1, msg=tag)

    def test_safety_relay_manufacturer_matches_its_part_number(self) -> None:
        for vendor in get_args(VendorProfile):
            relay = next(b for b in design(SAFETY, preferred_vendor=vendor).bom if b.category == "안전 릴레이")
            self.assertEqual("PNOZ" in relay.part_number, relay.manufacturer == "Pilz", (vendor, relay))

    def test_plc_addresses_symbols_and_outputs(self) -> None:
        for vendor in get_args(PlcVendor):
            with self.subTest(vendor):
                d = design(*self.LOADS, plc_vendor=vendor)
                addresses = [c.plc_address for c in d.plc_channels]
                symbols = [c.symbol for c in d.plc_channels]
                self.assertEqual(len(addresses), len(set(addresses)))
                self.assertEqual(len(symbols), len(set(symbols)))
                st = export_plc_st(d)
                declared = set(re.findall(r"^\s+(\w+)(?: AT \S+)? : ", st, re.M))
                body = re.sub(r"\(\*.*?\*\)", "", st.split("PROGRAM PRG_MainControl")[1], flags=re.S)
                self.assertFalse([s for s in declared if not s.isascii()])
                self.assertFalse(set(re.findall(r"\b(?:DI|DO|AI|AO)_\w+", body)) - declared)
                for c in d.plc_channels:
                    if c.io_type in ("DO", "AO"):
                        self.assertRegex(body, rf"\b{re.escape(c.symbol)}\b\s*:=", "output never written")
                names = {e.get("name") for e in ET.fromstring(export_plcopen_xml(d)).iter() if e.tag.endswith("}variable")}
                self.assertLessEqual(set(symbols), names)

    def test_interlock_uses_project_symbols_and_lists_what_it_cannot_do(self) -> None:
        d = design(load("CONV", "motor_inv", 1.5, 2), load("HTR", "heater", 3), SAFETY)
        r = generate_interlock_code(d, "비상정지 시 전체 정지, 히터 190도 초과 시 차단, 집진기 필터 차압 이상 시 5분 후 정지")
        known = {c.symbol for c in d.plc_channels}
        self.assertFalse(set(re.findall(r"\b(?:DI|DO|AI|AO)_\w+", r.st_code)) - known)
        self.assertIn("차압", " ".join(r.notes))


class InputTest(unittest.TestCase):
    def test_capacity_units(self) -> None:
        for cell, header, kw in (("2.2", "용량(kW)", 2.2), ("750W", "kW", 0.75), ("750", "용량(W)", 0.75), ("10 HP", "", 7.457), ("1,500", "W", 1.5), ("37kW", "W", 37)):
            self.assertAlmostEqual(parse_kw(cell, header) or 0, kw, 2, (cell, header))
        self.assertIsNone(parse_kw("추후 결정"))

    def test_plc_is_not_a_safety_level(self) -> None:
        self.assertIsNone(parse_safety_level("PLC"))
        self.assertEqual(parse_safety_level("PL e / Cat.4"), "PLe")

    def test_load_schedule_with_title_rows_and_gaps(self) -> None:
        csv = "현장 A 부하표,,,,\n작성일 2026-01-05,,,,\n태그,부하명,유형,용량(kW),수량\nP1,급수 펌프,직입,7.5,2\nP1,배수 펌프,직입,,1\nX9,미상 장치,???,1,1\n"
        units, skipped, warnings = parse_loads_file("loads.csv", csv.encode("cp949"), system_voltage=440)
        self.assertEqual([(u.power_kw, u.quantity, u.voltage) for u in units], [(7.5, 2, 440), (0.0, 1, 440)])
        self.assertEqual(len({u.tag for u in units}), 2)
        self.assertEqual(skipped, 1)
        self.assertTrue(any("미상 장치" in w for w in warnings))
        self.assertIn("INP-002", rules(design(*units, SAFETY, power_system="3P_440V_60Hz"), "ERROR"))

    def test_unreadable_files_are_refused(self) -> None:
        for name, data in (("old.xls", b"\xd0\xcf\x11\xe0" + b"0" * 600), ("broken.xlsx", b"PK\x03\x04 not a workbook")):
            with self.assertRaises(ImportFileError):
                parse_loads_file(name, data)

    def test_catalog_without_price_is_flagged(self) -> None:
        items, warnings = parse_catalog_file("db.csv", "분류,제조사,파트넘버,정격값,단가\nMCCB,LS ELECTRIC,TEST-50,50,\n".encode())
        self.assertEqual((items[0].rated_value, items[0].unit_price_krw), (50, 0))
        self.assertTrue(warnings)

    def test_specification_text(self) -> None:
        res = parse_nl_spec(CopilotParseRequest(prompt="3상 440V, 급수펌프 15HP 3대, 배관 히터 1,500W 단상 220V 6존, 안전 PLC 1식"))
        loads = {x.load_type: x for x in res.suggested_project.loads}
        self.assertEqual(res.suggested_project.settings.power_system, "3P_440V_60Hz")
        self.assertAlmostEqual(loads["motor_dol"].power_kw, 11.19, 1)
        self.assertEqual((loads["motor_dol"].quantity, loads["heater"].power_kw, loads["heater"].quantity, loads["heater"].voltage), (3, 1.5, 6, 220))
        self.assertTrue(res.extracted_notes)

    def test_specification_figures_are_not_misread(self) -> None:
        def read(text: str) -> tuple[Any, Any]:
            p = parse_nl_spec(CopilotParseRequest(prompt=text)).suggested_project
            return p.settings, next(x for x in p.loads if "추가" not in x.name)

        for text, kind, kw, qty in (
            ("펌프 1/2 HP 2대", "motor_dol", 0.373, 2), ("펌프 7 1/2 HP 1대", "motor_dol", 5.593, 1), ("모터 2 x 1.5kW", "motor_dol", 1.5, 2),
            ("교반기 모터 1.5~2.2kW 2대", "motor_dol", 2.2, 2), ("밸브 구동 모터 0.4kW 3대", "motor_dol", 0.4, 3), ("안전 도어 모터 1.5kW 1대", "motor_dol", 1.5, 1),
            ("냉각팬 0.75kW 2대", "motor_dol", 0.75, 2), ("호이스트 1.5kW 1대", "motor_dol", 1.5, 1), ("No. 2 pump 7.5 kW", "motor_dol", 7.5, 1),
        ):
            x = read(text)[1]
            self.assertEqual((x.load_type, round(x.power_kw, 3), x.quantity), (kind, kw, qty), text)
        self.assertEqual(read("컨베이어 인버터 1.5kW 속도 30 m/min")[1].cable_length_m, 15)
        self.assertEqual(read("펌프 2.2kW 1대 케이블 12.5m")[1].cable_length_m, 12.5)
        settings, pump = read("펌프 2.2kW 380V 2대, 제어전원 220V")
        self.assertEqual((settings.power_system, pump.voltage), ("3P_380V_60Hz", 380))
        self.assertEqual(read("펌프 5.5kW 1대, 주위온도 0~45℃")[0].ambient_temp_c, 45)
        self.assertEqual(read("Ambient temperature -10 to +40°C, pump 5.5 kW x 1")[0].ambient_temp_c, 40)

    def test_text_without_loads_creates_no_loads(self) -> None:
        res = parse_nl_spec(CopilotParseRequest(prompt="모터는 신뢰성 있는 제품을 사용한다."))
        self.assertEqual([], [x for x in res.suggested_project.loads if x.load_type in POWER])


class StartupTest(unittest.TestCase):
    def test_several_processes_can_create_the_database_together(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            code = "import sys; from pathlib import Path; from backend.storage import init_db; init_db(Path(sys.argv[1]))"
            procs = [subprocess.Popen([sys.executable, "-c", code, f"{folder}/a.db"], cwd=ROOT, stderr=subprocess.PIPE) for _ in range(4)]
            errors = [p.communicate()[1].decode()[-300:] for p in procs]
            self.assertEqual([p.returncode for p in procs], [0] * 4, errors)


if __name__ == "__main__":
    unittest.main()
