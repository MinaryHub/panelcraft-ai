"""Protection and switching of the power circuits: every test stands for a defect that a review found."""

from __future__ import annotations

import math
import unittest

from backend.engine.devices import expand_tag
from backend.engine.schematic import export_dxf
from backend.exporters import export_eplan_aml, export_fat_checklist_md
from backend.importers import parse_catalog_file
from backend.models import ComputedDesign, CustomCatalogItem, LoadCalculationResult
from backend.part_text import has_ac_coil, stated_icu_ka, stated_phases, stated_poles, stated_voltages
from backend.pipeline import compute_full_design
from tests.support import load, project
from tests.test_engineering import compute, rules

SAFETY = load("SAF", "safety_circuit", quantity=1, safety_level="PLd")
HEATER = {"power_factor": 1.0, "efficiency": 1.0}


def result(design: ComputedDesign, tag: str) -> LoadCalculationResult:
    return next(c for c in design.load_calculations if c.tag == tag)


def own_part(category: str, rated: float, spec: str, number: str = "OWN", icu_ka: float | None = None) -> CustomCatalogItem:
    return CustomCatalogItem(
        id=f"{category}-{number}", category=category, manufacturer="ACME", part_number=number, rated_value=rated, spec=spec, icu_ka=icu_ka)


def with_parts(parts: list[CustomCatalogItem], *loads, **settings) -> ComputedDesign:
    return compute_full_design(project(*loads, **settings), custom_catalog=parts, custom_macros=[])


class IncomingCableTest(unittest.TestCase):
    def test_an_existing_cable_that_is_too_thin_is_an_error(self) -> None:
        heater = load("H", "heater", power_kw=60, **HEATER)
        thin, thick = compute(heater, feeder_sq_mm2=4.0), compute(heater, feeder_sq_mm2=150.0)
        self.assertIn("ERC-015", rules(thin))
        self.assertIn("ERC-016", rules(thin, "WARNING"))
        self.assertFalse({"ERC-015", "ERC-016"} & (rules(thick) | rules(thick, "WARNING")))
        self.assertEqual((thin.power_summary.main_wire_sq, thick.power_summary.main_wire_sq), (4.0, 150.0))
        self.assertGreater(thin.power_summary.main_wire_voltage_drop_pct, 2.0)


class DriveInputTest(unittest.TestCase):
    def test_circuits_are_sized_for_the_input_current_of_the_drive(self) -> None:
        # ATV320U22M2C: 23.9 A at 200 V single-phase (Schneider data sheet), the motor formula gives 13.4 A.
        design = compute(load("P", "motor_inv", power_kw=2.2, voltage=220, phases=1), SAFETY, preferred_vendor="Schneider Electric", power_system="1P_220V_60Hz")
        pump = result(design, "P")
        self.assertGreaterEqual(pump.rated_current_a, 23.9)
        self.assertGreaterEqual(pump.breaker_rating_a, 23.9)
        self.assertGreaterEqual(pump.wire_ampacity_a, pump.breaker_rating_a)
        self.assertIn("23.9 A", pump.formula_trace)

    def test_a_drive_without_a_stated_input_current_says_so(self) -> None:
        design = compute(load("A", "servo", power_kw=0.75, voltage=220, phases=1), SAFETY)
        self.assertIn("타사 자료의 최댓값", result(design, "A").formula_trace)


class TransformerTest(unittest.TestCase):
    def test_the_breaking_capacity_behind_the_transformer_is_that_of_its_secondary_voltage(self) -> None:
        # The LS Electric breaker has 35 kA at 220 V and 10 kA at 480 V.
        loads = load("AX", "servo", power_kw=2, voltage=220, phases=3), load("M", "motor_dol", power_kw=5.5, voltage=480), SAFETY
        design = compute(*loads, power_system="3P_480V_60Hz")
        self.assertGreater(result(design, "AX").breaker_icu_ka, result(design, "M").breaker_icu_ka)

    def test_the_secondary_has_an_overload_protection(self) -> None:
        for quantity in (1, 4, 12):
            design = compute(load("AX", "servo", power_kw=0.75, quantity=quantity, voltage=220, phases=1), SAFETY)
            summary = design.power_summary
            assert summary.transformer_kva
            busbar = next(c for c in summary.supply_circuits if c.breaker_tag == "-QT2")
            rated_a = summary.transformer_kva * 1000 / ((math.sqrt(3) if summary.transformer_phases == 3 else 1) * 220)
            with self.subTest(quantity):
                self.assertLessEqual(busbar.breaker_rating_a, rated_a * 1.25)
                self.assertLessEqual(busbar.current_a, busbar.breaker_rating_a)
                self.assertIn("-QT2", {tag for item in design.bom for tag in item.iec_tags})
                self.assertIn("-QT2", {c.tag for c in design.panel_layout.components})
                self.assertIn(">-QT2<", design.schematic_sheets[0].svg)

    def test_selectivity_names_the_breaker_that_is_ahead(self) -> None:
        design = compute(load("P", "motor_dol", power_kw=30), load("AX", "servo", power_kw=2, voltage=220, phases=3), SAFETY)
        ahead = {c.tag: (c.upstream_tag, c.upstream_rating_a) for c in design.power_summary.selectivity_checks}
        busbar = next(c for c in design.power_summary.supply_circuits if c.breaker_tag == "-QT2")
        self.assertEqual(ahead["AX"], ("-QT2", busbar.breaker_rating_a))
        self.assertEqual(ahead["P"], ("-Q0", design.power_summary.main_breaker_rating_a))

    def test_the_assumed_cable_is_checked_for_every_breaker(self) -> None:
        settings = {"supply_transformer_kva": 500, "supply_impedance_pct": 4.5, "feeder_length_m": 25}
        design = compute(load("P", "motor_dol", power_kw=75), load("I", "motor_inv", power_kw=5.5), **settings)
        summary = design.power_summary
        self.assertLess(summary.ik3_main_ka, summary.ik3_without_feeder_ka)
        weak = {
            c.tag for c in design.load_calculations
            if summary.ik3_main_ka <= c.breaker_icu_ka < summary.ik3_without_feeder_ka
        }
        if weak:
            self.assertIn("ERC-013", rules(design, "WARNING"))


class SafetyContactorTest(unittest.TestCase):
    loads = (
        load("INV", "motor_inv", power_kw=2.2, quantity=3), load("AX", "servo", power_kw=0.75, quantity=2, voltage=220, phases=1),
        load("HTR", "heater", power_kw=6, **HEATER), load("PMP", "motor_dol", power_kw=7.5),
        SAFETY,
    )

    def test_every_supply_of_a_motion_load_is_switched(self) -> None:
        design = compute(*self.loads)
        groups = {g.source_tag: g for g in design.power_summary.safety_groups}
        self.assertEqual({source: g.switch_tags for source, g in groups.items()}, {"-Q0": ["-K_S1", "-K_S2"], "-T1": ["-K_S3", "-K_S4"]})
        for calc in design.load_calculations:
            motion = calc.load_type in ("motor_inv", "servo", "motor_dol")
            self.assertEqual(calc.safety_tags, groups[calc.source_tag].switch_tags if motion else [], calc.tag)
        for source, group in groups.items():
            currents = sum(c.rated_current_a * c.quantity for c in design.load_calculations if c.source_tag == source and c.safety_tags)
            self.assertGreaterEqual(group.contactor_rating_a, group.current_a)
            self.assertLessEqual(group.current_a, currents + 0.1)
        mounted = {c.tag for c in design.panel_layout.components}
        ordered = [tag for item in design.bom for group in item.iec_tags for tag in expand_tag(group)]
        for tag in ("-K_S1", "-K_S2", "-K_S3", "-K_S4"):
            self.assertIn(tag, mounted)
            self.assertEqual(ordered.count(tag), 1)

    def test_drawings_and_documents_show_the_main_contacts(self) -> None:
        design = compute(*self.loads)
        sheet = next(s for s in design.schematic_sheets if s.title == "Safety Contactors")
        for text in ("-K_S1", "-K_S4", "behind -Q0", "behind -QT2"):
            self.assertIn(text, sheet.svg)
        power = next(s for s in design.schematic_sheets if s.code.startswith("SH-02"))
        self.assertIn("via -K_S1, -K_S2", power.svg)
        self.assertIn("via -K_S3, -K_S4", power.svg)
        self.assertIn("via -K_S1, -K_S2", export_dxf(design.project, design.power_summary, design.load_calculations, "Test"))
        self.assertIn("SafetyContactors", export_eplan_aml(design))
        self.assertIn("-K_S3, -K_S4", export_fat_checklist_md(design))

    def test_a_panel_without_a_safety_circuit_has_no_safety_contactors(self) -> None:
        design = compute(*self.loads[:-1])
        self.assertEqual(design.power_summary.safety_groups, [])
        self.assertNotIn("Safety Contactors", [s.title for s in design.schematic_sheets])

    def test_the_wiring_of_sto_is_left_to_the_designer_and_said_so(self) -> None:
        self.assertIn("SAF-004", rules(compute(*self.loads), "WARNING"))


class CompanyPartTest(unittest.TestCase):
    def test_voltage_and_poles_of_company_parts_count(self) -> None:
        heater = load("H", "heater", power_kw=9, **HEATER)
        for spec, used in (("3P 20A 480V", True), ("3P 20A", True), ("3P 20A AC220V", False), ("1P 20A 480V", False)):
            design = with_parts([own_part("MCCB", 20, spec)], heater, power_system="3P_380V_60Hz")
            with self.subTest(spec):
                self.assertEqual(result(design, "H").breaker_part == "OWN", used)

    def test_contactors_need_a_24_v_coil(self) -> None:
        motor = load("M", "motor_dol", power_kw=5.5)
        for number, spec, used in (("K-18 DC24V", "18A AC-3", True), ("K-18 AC220V", "18A AC-3", False), ("K-18", "18A, coil 230VAC", False)):
            design = with_parts([own_part("MC", 18, spec, number)], motor)
            with self.subTest(number):
                self.assertEqual(result(design, "M").contactor_part == number, used)

    def test_drives_have_to_fit_the_supply(self) -> None:
        motor = load("M", "motor_inv", power_kw=1.5)
        for spec, used in (("3P 380-480V 1.5kW", True), ("1상 200-240V 1.5kW", False), ("3상 200-240V 1.5kW", False)):
            with self.subTest(spec):
                self.assertEqual(result(with_parts([own_part("INVERTER", 1.5, spec)], motor), "M").drive_part == "OWN", used)

    def test_ratings_with_a_fraction_are_kept(self) -> None:
        small = with_parts([own_part("MCCB", 0.63, "3P 0.63A 690V", icu_ka=50)], load("M", "motor_dol", power_kw=0.1))
        self.assertEqual(result(small, "M").breaker_rating_a, 0.63)
        heater = with_parts([own_part("MCCB", 12.5, "3P 12.5A 480V", icu_ka=50)], load("H", "heater", power_kw=6.5, **HEATER))
        self.assertEqual(result(heater, "H").breaker_rating_a, 12.5)
        self.assertGreaterEqual(result(heater, "H").wire_ampacity_a, 12.5)

    def test_reading_the_text_of_a_part(self) -> None:
        self.assertEqual(stated_voltages("3P 380-480V, coil DC24V"), [(380, 480)])
        self.assertEqual((stated_poles("MCCB 3P 30A"), stated_phases("1상 220V 0.75kW")), (3, {1}))
        self.assertEqual([stated_icu_ka(t) for t in ("415V 36kA", "50/36/25 kA", "3P 30A")], [36, 25, None])
        self.assertEqual([has_ac_coil(t) for t in ("MC-32a AC220V", "MC-32a DC24V", "32A AC380V")], [True, False, False])

    def test_breaking_capacity_is_only_read_where_it_is_stated(self) -> None:
        def read(column: str, value: str) -> float | None:
            text = f'Category,Manufacturer,Part Number,Rated A,{column},Price\nMCCB,ACME,X30,30,"{value}",50000\n'
            return parse_catalog_file("parts.csv", text.encode())[0][0].icu_ka

        self.assertIsNone(read("Particulars", "30 frame"))
        self.assertEqual([read("Icu", v) for v in ("36", "36 kA", "415V 36kA", "50/36/25", "50/36/25 kA")], [36, 36, 36, 25, 25])
        self.assertEqual(read("Icu (kA)", "42"), 42)


class PlcTest(unittest.TestCase):
    def test_relays_follow_the_channels_when_unit_tags_look_alike(self) -> None:
        design = compute(load("CONV", "motor_dol", power_kw=1.5, quantity=2), load("CONV_01", "motor_dol", power_kw=0.4), SAFETY)
        self.assertIn("DRC-001", rules(design))
        used = [ch.relay_tag for ch in design.plc_channels if ch.relay_tag]
        self.assertEqual(sorted(used), ["-KA1", "-KA2", "-KA3"])

    def test_a_plc_rack_stays_on_one_mounting_plate(self) -> None:
        loads = load("SEN", "sensor_group", quantity=300), load("SOL", "solenoid_group", quantity=60), load("INV", "motor_inv", power_kw=1.5, quantity=8), SAFETY
        for vendor in ("Siemens", "Rockwell Automation", "Beckhoff", "LS Electric"):
            design = compute(*loads, plc_vendor=vendor)
            layout = design.panel_layout
            modules = [c for c in layout.components if c.tag.startswith("-A1.")]
            with self.subTest(vendor):
                if not modules:
                    self.assertTrue(any(issue.code == "LAY-004" and "-A1.0" in issue.targets for issue in layout.layout_issues))
                    continue
                modules.sort(key=lambda c: int(c.tag.split(".")[1]))
                joints = sum(abs(right.x_mm - left.x_mm - left.w_mm) > 1.0 for left, right in zip(modules, modules[1:]))
                racks = sum(b.quantity for b in design.bom if "베이스 I/O" in b.spec or "Base" in b.spec) if vendor == "LS Electric" else 1
                self.assertLessEqual(joints, max(racks, 1) - 1)

    def test_a_position_with_one_coordinate_keeps_the_other(self) -> None:
        panel = project(load("M", "motor_dol", power_kw=1.5), SAFETY)
        panel.layout_overrides = {"-Q0": {"x_mm": 40}}
        placed = next(c for c in compute_full_design(panel, custom_catalog=[], custom_macros=[]).panel_layout.components if c.tag == "-Q0")
        self.assertEqual(placed.x_mm, 40)


if __name__ == "__main__":
    unittest.main()
