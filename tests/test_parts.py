"""Part numbers and ratings from the manufacturers' catalogues, and the circuits, sizes and heat that follow from them."""

from __future__ import annotations

import re
import unittest
from typing import get_args

from backend.catalog import (
    BREAKERS_3P,
    CONTACTORS,
    DRIVES,
    ENCLOSURES,
    PLC_CATALOG,
    coil_power,
    select_breaker,
    select_contactor,
    voltage_matches,
)
from backend.engine.layout import PLATE_MARGIN_W
from backend.engine.thermal import analyse_thermal
from backend.importers import export_catalog_template_csv, parse_catalog_file
from backend.models import BomItem, ComputedDesign, PlcVendor, VendorProfile
from backend.outlines import breaker_size, drive_size
from backend.overload_relays import OVERLOAD_RELAYS, select_overload_relay
from backend.pipeline import compute_full_design
from tests.support import load, project
from tests.test_engineering import STANDARD_LOADS, compute, rules

SAFETY = load("SAF", "safety_circuit", quantity=1, safety_level="PLd")


def one(design: ComputedDesign, category: str) -> BomItem:
    (item,) = (b for b in design.bom if b.category == category)
    return item


class CatalogTest(unittest.TestCase):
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
            with self.subTest(part):
                self.assertEqual(table.get((vendor, part)), rating)

    def test_the_first_match_is_the_smallest(self) -> None:
        for table in (*BREAKERS_3P.values(), *CONTACTORS.values()):
            ratings = [x.rated_a for x in table]
            self.assertEqual(ratings, sorted(set(ratings)))
        for rows in DRIVES.values():
            numbers = [(d.drive_kind, d.part_number) for d in rows]
            self.assertEqual(len(numbers), len(set(numbers)))

    def test_part_numbers_that_do_not_exist_are_gone(self) -> None:
        parts = [x.part_number for table in (BREAKERS_3P, CONTACTORS, DRIVES) for rows in table.values() for x in rows]
        parts += [item.part_number for modules in PLC_CATALOG.values() for item in modules.values()]
        wrong = re.compile(
            r"LV4296|^S-T|OM-MCCB|J7KC|NF400-SV|NF63-SV|C250F|C400F|L7NHB|ATV320U0\d{3}|SC-N|CX2100|NX-PA9001|NX-AD4608|R88D-1SN20H|MX2-A40\d{3}-E$"
        )
        self.assertEqual([part for part in parts if wrong.search(part)], [])

    def test_breaking_capacity_follows_the_voltage(self) -> None:
        for vendor, required_a, volts, icu in (
            ("LS Electric", 25, 220, 35), ("LS Electric", 25, 380, 22), ("LS Electric", 25, 440, 18), ("LS Electric", 25, 480, 10),
            ("Siemens", 90, 480, 7), ("Mitsubishi Electric", 300, 440, 42), ("Schneider Electric", 390, 220, 40),
            ("ABB", 200, 440, 25), ("Fuji Electric", 40, 480, 8), ("LS Electric", 25, 690, 0),
        ):
            with self.subTest(f"{vendor} {required_a} A {volts} V"):
                breaker = select_breaker(vendor, required_a, volts)
                assert breaker
                self.assertEqual(breaker.icu_ka, icu)
        for system, volts, icu in (("3P_380V_60Hz", 380, 22), ("3P_480V_60Hz", 480, 10)):
            design = compute(load("M", "motor_dol", power_kw=5.5, voltage=volts), SAFETY, power_system=system)
            self.assertEqual((design.power_summary.main_breaker_icu_ka, design.load_calculations[0].breaker_icu_ka), (icu, icu))

    def test_overload_relays_cover_the_setting(self) -> None:
        self.assertLessEqual(set(OVERLOAD_RELAYS), {c.part_number for rows in CONTACTORS.values() for c in rows})
        for vendor in get_args(VendorProfile):
            for setting in (0.3, 1.05, 2, 3.4, 4.8, 7, 9.5, 12, 14.7, 18, 28, 37, 44, 55, 69, 88, 104):
                contactor = select_contactor(vendor, setting * 1.15)
                relay = contactor and select_overload_relay(contactor, setting)
                if relay:
                    self.assertTrue(relay.min_a <= setting <= relay.max_a, f"{relay} {setting} A")
        # The tables of the manufacturers leave gaps. There the setting is named instead of a guessed part number.
        contactor = select_contactor("Schneider Electric", 71 * 1.15)
        assert contactor
        self.assertIsNone(select_overload_relay(contactor, 71))
        design = compute(load("M", "motor_dol", power_kw=37), SAFETY, preferred_vendor="Schneider Electric")
        self.assertEqual(one(design, "열동계전기 (THR)").lifecycle_status, "Confirm part number")

    def test_drives_fit_the_supply_voltage(self) -> None:
        for system, volts in (("3P_220V_60Hz", 220), ("3P_440V_60Hz", 440)):
            for vendor in get_args(VendorProfile):
                design = compute(load("M", "motor_inv", power_kw=2.2, voltage=volts), SAFETY, power_system=system, preferred_vendor=vendor)
                part = design.load_calculations[0].drive_part
                found = [d for d in DRIVES[vendor] if d.part_number == part]
                with self.subTest(f"{vendor} {volts} V"):
                    self.assertTrue(voltage_matches(volts, found[0].voltage_v) if found else "drive" in {u.item for u in design.power_summary.unresolved_parts})

    def test_nothing_is_selected_beyond_the_range_of_the_manufacturer(self) -> None:
        for vendor, kind, kw in (
            ("Omron", "motor_inv", 18.5), ("Schneider Electric", "motor_inv", 18.5), ("LS Electric", "motor_inv", 30), ("ABB", "servo", 0.4),
            ("Schneider Electric", "servo", 2.0), ("Siemens", "servo", 3.0), ("Omron", "motor_dol", 75), ("Mitsubishi Electric", "motor_dol", 55),
        ):
            volts = {"voltage": 220, "phases": 1} if kind == "servo" and kw < 1 else {}
            design = compute(load("X", kind, power_kw=kw, **volts), SAFETY, preferred_vendor=vendor)
            with self.subTest(f"{vendor} {kind} {kw} kW"):
                self.assertTrue(design.power_summary.unresolved_parts)
                self.assertIn("ERC-007", rules(design))

    def test_products_without_a_known_type_name_no_manufacturer(self) -> None:
        design = compute(*STANDARD_LOADS)
        for item in design.bom:
            if item.lifecycle_status == "Confirm part number":
                self.assertEqual(item.manufacturer, "-", item.category)
        self.assertGreaterEqual(sum(b.manufacturer == "-" and b.category.startswith(("서킷", "강압")) for b in design.bom), 2)

    def test_surge_protector_follows_the_mains(self) -> None:
        three = compute(load("M", "motor_dol", power_kw=1.5), SAFETY)
        single = compute(load("H", "heater", power_kw=1.5, voltage=220, phases=1), SAFETY, power_system="1P_220V_60Hz")
        for design, part in ((three, "VAL-MS 320/3+0"), (single, "VAL-MS 320/1+1")):
            self.assertEqual(one(design, "서지 보호기 (SPD)").part_number, part)
            self.assertIn(part, {c.part_number for c in design.panel_layout.components})
            self.assertIn(part, design.schematic_sheets[0].svg)

    def test_company_parts_can_state_their_breaking_capacity(self) -> None:
        text = "제조사,품번,분류,정격,단위,Icu,단가\nLS Electric,OWN-50,BREAKER,50,A,65,90000\nLS Electric,OWN-60,BREAKER,60,A,,80000\n"
        items, _ = parse_catalog_file("parts.csv", text.encode())
        self.assertEqual([item.icu_ka for item in items], [65, None])
        design = compute_full_design(project(load("M", "motor_dol", power_kw=5.5), SAFETY), custom_catalog=items[:1], custom_macros=[])
        self.assertEqual((design.power_summary.main_breaker_part, design.power_summary.main_breaker_icu_ka), ("OWN-50", 65))
        self.assertIn("TRANSFORMER", {item.category for item in parse_catalog_file("t.csv", export_catalog_template_csv().encode())[0]})


class SupplyCircuitTest(unittest.TestCase):
    """The equipment of the panel itself needs breakers, wires and transformer power too."""

    def test_every_consumer_has_a_protected_supply(self) -> None:
        for system, volts, phases in (("3P_380V_60Hz", 380, 3), ("3P_480V_60Hz", 480, 3), ("3P_220V_60Hz", 220, 3), ("1P_220V_60Hz", 220, 1)):
            for ambient, count in ((25, 1), (35, 6), (44, 3)):
                motor = load("M", "motor_inv", power_kw=1.5, quantity=count, voltage=volts, phases=phases)
                design = compute(motor, SAFETY, power_system=system, ambient_temp_c=ambient)
                summary = design.power_summary
                circuits = {c.device_tag: c for c in summary.supply_circuits}
                thermal = summary.thermal_analysis
                assert thermal
                with self.subTest(system=system, ambient=ambient, cooling=thermal.cooling_mode):
                    coolers = [c for c in circuits.values() if c.field]
                    self.assertEqual(len(coolers), 0 if thermal.cooling_mode == "NATURAL" else thermal.cooling_units)
                    self.assertLessEqual({"-G1", "-A1.0"}, set(circuits))
                    self.assertEqual("-T1" in circuits, bool(summary.transformer_part))
                    on_plate = {c.tag for c in design.panel_layout.components}
                    for c in circuits.values():
                        self.assertIn(c.breaker_tag, on_plate)
                        self.assertGreaterEqual(c.breaker_rating_a, c.current_a)
                        self.assertIn(c.source_tag, {"-Q0", "-T1"} if summary.transformer_part else {"-Q0"})
                    for c in coolers:
                        self.assertEqual(sum(t.to_device == c.device_tag for t in design.terminals), 3)

    def test_transformer_carries_uneven_single_phase_loads(self) -> None:
        # Currents of n equal single-phase loads between the lines of a three-phase supply, per line and load
        per_line = {1: 1.0, 2: 3**0.5, 3: 3**0.5, 5: 7**0.5}
        for kw, count in ((7.0, 1), (2.0, 3), (1.0, 5), (2.0, 2)):
            for extra in ((), (load("SRV", "servo", power_kw=0.4, voltage=220, phases=3),)):
                design = compute(load("H", "heater", power_kw=kw, quantity=count, voltage=220, phases=1, power_factor=1.0, efficiency=1.0), *extra)
                summary = design.power_summary
                heater = next(c for c in design.load_calculations if c.tag == "H")
                with self.subTest(kw=kw, count=count, three_phase_load=bool(extra)):
                    if extra:
                        self.assertEqual(summary.transformer_phases, 3)
                    three = summary.transformer_phases == 3
                    rated_a = summary.transformer_kva * 1000 / 220 / (3**0.5 if three else 1)
                    self.assertGreaterEqual(rated_a, heater.rated_current_a * (per_line[count] if three else count))

    def test_contactor_coils_load_the_24_v_supply(self) -> None:
        small, large = (compute(load("M", "motor_dol", power_kw=kw, quantity=6), preferred_vendor="Schneider Electric") for kw in (2.2, 30))
        self.assertGreater(large.power_summary.total_dc24v_current_a, 6 * 22 / 24)  # LC1D80BD: 22 W each
        self.assertGreater(large.power_summary.smps_capacity_a, small.power_summary.smps_capacity_a)
        for vendor in get_args(VendorProfile):
            design = compute(load("M", "motor_dol", power_kw=45), SAFETY, preferred_vendor=vendor)
            strongest = max(c.coil_pull_in_a for c in design.load_calculations)
            if "smps" not in {u.item for u in design.power_summary.unresolved_parts}:
                self.assertGreaterEqual(design.power_summary.smps_capacity_a, strongest, vendor)
        self.assertGreaterEqual(coil_power("unknown type", 60).pull_in_w, coil_power("unknown type", 60).holding_w)

    def test_plc_outputs_switch_coils_through_relays(self) -> None:
        design = compute(
            load("PUMP", "motor_dol", power_kw=2.2, quantity=2), load("FAN", "motor_dol", power_kw=0.75),
            load("SOL", "solenoid_group", quantity=3), load("INV", "motor_inv", power_kw=1.5), SAFETY,
        )
        relays = [ch.relay_tag for ch in design.plc_channels if ch.relay_tag]
        self.assertEqual(sorted(relays), ["-KA1", "-KA2", "-KA3", "-KY1", "-KY2", "-KY3"])
        self.assertEqual(one(design, "릴레이 보드").quantity, 6)
        strips = {c.tag: c.label for c in design.panel_layout.components}
        self.assertEqual([strips[tag][-2:] for tag in ("-KA1", "-KA3", "-KY1")], ["×2", "×1", "×3"])
        drawn = "".join(sheet.svg for sheet in design.schematic_sheets)
        for tag in relays:
            self.assertIn(f">{tag} → ", drawn)

    def test_plc_racks_hold_every_module(self) -> None:
        for vendor in get_args(PlcVendor):
            for points in (4, 60, 400):
                design = compute(load("SEN", "sensor_group", quantity=points), load("SOL", "solenoid_group", quantity=points // 4), plc_vendor=vendor)
                parts = {b.part_number: b.quantity for b in design.bom if b.category.startswith("PLC")}
                modules = [m for m in design.plc_modules if m.channels]
                slots = 0
                for part, count in parts.items():
                    if match := re.fullmatch(r"(?:R[36]|XGB-[ME]|1756-A)(\d+)[AB]?", part):
                        slots += int(match[1]) * count - part.startswith("1756")
                with self.subTest(vendor=vendor, modules=len(modules)):
                    if "plc_rack" in {u.item for u in design.power_summary.unresolved_parts}:
                        self.assertIn("ERC-007", rules(design))
                    elif vendor in ("Mitsubishi Electric", "LS Electric", "Rockwell Automation"):
                        self.assertGreaterEqual(slots, len(modules))
                    supplies = [c for c in design.power_summary.supply_circuits if c.device_tag.startswith("-A") and not c.field]
                    self.assertEqual(len(supplies), sum(b.quantity for b in design.bom if b.category == "PLC (PSU)"))
                    digital = sum(m.module_type in ("DI", "DO") for m in modules)
                    connectors = {"Mitsubishi Electric": ("A6CON1", digital), "LS Electric": ("1473381-1", digital), "Siemens": ("6ES7592-1AM00-0XB0", len(modules))}
                    if vendor in connectors:
                        self.assertEqual(parts[connectors[vendor][0]], connectors[vendor][1])

    def test_breaking_capacity_is_checked_at_the_busbar(self) -> None:
        design = compute(load("H", "heater", power_kw=5.5), load("INV", "motor_inv", power_kw=22), SAFETY, supply_transformer_kva=1000, feeder_length_m=2)
        summary = design.power_summary
        self.assertGreater(summary.ik3_main_ka, 18)
        weak = [c.breaker_tag for c in summary.supply_circuits if c.breaker_icu_ka and c.breaker_icu_ka < c.fault_ka]
        weak += [c.tag for c in summary.selectivity_checks if not c.breaking_ok]
        self.assertEqual(bool(weak), "ERC-005" in rules(design))
        for check in summary.selectivity_checks:
            self.assertEqual(check.breaking_ok, not check.downstream_icu_ka or check.downstream_icu_ka >= check.ik3_branch_ka)

    def test_a_larger_existing_cable_raises_the_fault_current(self) -> None:
        motor = load("M", "motor_dol", power_kw=5.5)
        small, large = (compute(motor, feeder_sq_mm2=sq).power_summary for sq in (16, 150))
        self.assertGreater(large.ik3_main_ka, small.ik3_main_ka)
        self.assertEqual((small.feeder_sq_assumed, compute(motor).power_summary.feeder_sq_assumed), (False, True))

    def test_declared_short_circuit_rating_is_used(self) -> None:
        summary = compute(load("M", "motor_dol", power_kw=5.5), standard="UL 508A", declared_sccr_ka=35).power_summary
        self.assertEqual(summary.panel_sccr_ka, 35)


class EnclosureTest(unittest.TestCase):
    def test_sizes_are_sold(self) -> None:
        self.assertEqual(
            {(e.part_number, e.width // e.bays, e.height, e.depth) for e in ENCLOSURES},
            {("AX 1281.000", 800, 1200, 400), ("VX 8005.000", 1000, 2000, 500), ("VX 8206.000", 1200, 2000, 600), ("VX 8806.000", 800, 2000, 600)},
        )

    def test_bays_side_panels_and_kits_are_in_the_parts_list(self) -> None:
        design = compute(load("CONV", "motor_inv", power_kw=2.2, quantity=10), load("HTR", "heater", power_kw=6, quantity=6), SAFETY)
        layout = design.panel_layout
        bays = one(design, "제어반 외함").quantity
        self.assertGreater(bays, 1)
        bay_w = layout.enclosure_w_mm // bays
        self.assertEqual({800: "VX 8806.000", 1200: "VX 8206.000"}[bay_w], one(design, "제어반 외함").part_number)
        self.assertEqual((one(design, "외함 측판").quantity, one(design, "외함 연립 키트").quantity), (1, bays - 1))
        # Every bay has its own plate, so nothing is mounted across the gap between two of them.
        for c in layout.components:
            if c.zone != "TERMINAL":
                bay = int(c.x_mm // bay_w)
                self.assertLessEqual(c.x_mm + c.w_mm, bay_w * (bay + 1) - PLATE_MARGIN_W, c.tag)
        self.assertEqual(layout.layout_issues, [])

        moved = project(load("CONV", "motor_inv", power_kw=2.2, quantity=10), load("HTR", "heater", power_kw=6, quantity=6), SAFETY)
        moved.layout_overrides = {"-Q0": {"x_mm": bay_w - 100, "y_mm": 70}}
        self.assertIn("LAY-005", rules(compute_full_design(moved, custom_catalog=[], custom_macros=[])))

    def test_a_small_panel_gets_the_small_enclosure(self) -> None:
        design = compute(load("A", "motor_dol", power_kw=1.5), load("B", "motor_dol", power_kw=2.2))
        self.assertEqual(one(design, "제어반 외함").part_number, "AX 1281.000")
        self.assertFalse({r for r in rules(design) if r.startswith("LAY")})

    def test_every_device_is_on_the_plate_or_named_in_an_error(self) -> None:
        loads = (
            load("CONV", "motor_inv", power_kw=2.2, quantity=14), load("P", "motor_dol", power_kw=1.5, quantity=5), load("HTR", "heater", power_kw=6, quantity=9),
            load("SRV", "servo", power_kw=0.75, quantity=4, voltage=220, phases=1), load("Y", "solenoid_group", quantity=70), load("B", "sensor_group", quantity=90), SAFETY,
        )
        design = compute(*loads)
        placed = {c.tag for c in design.panel_layout.components}
        wanted = {f"-Q{i}" for i in range(33)} | {f"-U{i}" for i in range(1, 19)} | {"-T1", "-G1", "-F0"}
        missing = wanted - placed
        if missing:
            named = {tag for issue in design.panel_layout.layout_issues if issue.severity == "ERROR" for tag in issue.targets}
            self.assertLessEqual(missing, named)
        relays = [c for c in design.panel_layout.components if c.tag.startswith("-KY")]
        self.assertEqual(sum(int(c.label.rsplit("×", 1)[1]) for c in relays), 70)

    def test_device_sizes_are_those_of_the_data_sheets(self) -> None:
        self.assertEqual([breaker_size(40, part)[0] for part in ("ABS53c/40", "3VA1140-4ED32-0AA0")], [75, 77])
        drive = compute(load("M", "motor_inv", power_kw=5.5), preferred_vendor="Mitsubishi Electric").load_calculations[0].drive_part
        assert drive
        self.assertEqual(drive_size("inverter", 5.5, drive)[:2], (220, 150))

    def test_the_drawing_is_to_scale(self) -> None:
        layout = compute(load("SOL", "solenoid_group", quantity=16), SAFETY).panel_layout
        found = re.search(r'data-scale="([\d.]+)"', layout.svg)
        assert found
        scale = float(found[1])
        drawn = re.findall(
            r'data-device="([^"]+)"[^>]*data-w-mm="([\d.]+)" data-h-mm="([\d.]+)">.*?<rect x="0" y="0" width="([\d.]+)" height="([\d.]+)"', layout.svg
        )
        self.assertEqual(sorted(tag for tag, *_ in drawn), sorted(c.tag for c in layout.components))
        for tag, w_mm, h_mm, width, height in drawn:
            self.assertAlmostEqual(float(w_mm) * scale, float(width), delta=0.1, msg=tag)
            self.assertAlmostEqual(float(h_mm) * scale, float(height), delta=0.1, msg=tag)

    def test_cooler_output_follows_the_ambient_temperature(self) -> None:
        def cooling(heat_w: float, ambient: float) -> tuple[str, str, int, float]:
            result = analyse_thermal(800, 1200, 400, "freestanding_all_open", ambient, 45.0, heat_w, 4).analysis
            return result.cooling_mode, result.recommended_cooling_part, result.cooling_units, result.recommended_cooling_capacity_w

        self.assertEqual(cooling(900, 50), ("PANEL_AC", "SK 3485.830", 1, 1100))
        self.assertEqual(cooling(900, 42)[0], "PANEL_AC")
        self.assertGreater(cooling(900, 42)[3], 900)
        self.assertEqual(cooling(450, 35)[:2], ("FILTER_FAN", "SK 3241.700"))

if __name__ == "__main__":
    unittest.main()
