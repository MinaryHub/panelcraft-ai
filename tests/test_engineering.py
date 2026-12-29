"""Properties every design has to fulfil, and the defects that earlier versions had."""

from __future__ import annotations

import csv
import io
import re
import unittest
import xml.etree.ElementTree as ET
from itertools import combinations
from typing import get_args

from openpyxl import load_workbook

from backend.engine.copilot import SpecNotUnderstoodError, generate_interlock_code, parse_nl_spec
from backend.engine.fault import cable_impedance, fault_current_ka, transformer_impedance
from backend.exporters import (
    export_bom_csv,
    export_engineering_dossier_html,
    export_eplan_aml,
    export_fat_checklist_md,
    export_plcopen_xml,
    export_schedules_xlsx,
    export_terminals_csv,
)
from backend.importers import parse_loads_file
from backend.models import ComputedDesign, CopilotParseRequest, PlcVendor, PowerSystem, VendorProfile
from backend.pipeline import compute_full_design
from backend.seeds import demo_projects
from tests.support import load, project

STANDARD_LOADS = (
    load("INV", "motor_inv", power_kw=1.5, quantity=4),
    load("SRV", "servo", power_kw=0.75, quantity=2, voltage=220, phases=1),
    load("PMP", "motor_dol", power_kw=5.5, quantity=2),
    load("HTR", "heater", power_kw=6, power_factor=1.0, efficiency=1.0),
    load("SOL", "solenoid_group", quantity=20),
    load("SEN", "sensor_group", quantity=30),
    load("SAF", "safety_circuit", quantity=3, safety_level="PLd"),
)


def compute(*loads, **settings) -> ComputedDesign:
    return compute_full_design(project(*loads, **settings), custom_catalog=[], custom_macros=[])


def rules(design: ComputedDesign, severity: str = "ERROR") -> set[str]:
    return {r.rule_id for r in design.rule_checks if r.severity == severity}


class InvariantTest(unittest.TestCase):
    def check(self, design: ComputedDesign) -> None:
        for c in design.load_calculations:
            if c.breaker_part.startswith("NOT SELECTED") or c.wire_sq == 0:
                continue
            self.assertLessEqual(c.design_current_a, c.breaker_rating_a, f"{c.tag}: Ib <= In")
            if c.load_type != "motor_dol":  # there the overload relay protects the cable
                self.assertLessEqual(c.breaker_rating_a, c.wire_ampacity_a, f"{c.tag}: In <= Iz")
            self.assertLessEqual(c.design_current_a, c.wire_ampacity_a, f"{c.tag}: Ib <= Iz")
        s = design.power_summary
        if not s.main_breaker_part.startswith("NOT SELECTED"):
            self.assertLessEqual(s.total_demand_current_a, s.main_breaker_rating_a)
            self.assertLessEqual(s.main_breaker_rating_a, s.main_wire_ampacity_a)
            self.assertLessEqual(s.total_dc24v_current_a, s.smps_capacity_a)

        # Everything on the plate is in the BOM, exactly once, and nothing overlaps.
        tags = [c.tag for c in design.panel_layout.components]
        self.assertEqual(len(tags), len(set(tags)))
        for a, b in combinations(design.panel_layout.components, 2):
            apart = a.x_mm + a.w_mm <= b.x_mm + 0.01 or b.x_mm + b.w_mm <= a.x_mm + 0.01
            apart = apart or a.y_mm + a.h_mm <= b.y_mm + 0.01 or b.y_mm + b.h_mm <= a.y_mm + 0.01
            self.assertTrue(apart, f"{a.tag} overlaps {b.tag}")
        self.assertEqual(design.bom_total_krw, sum(b.total_price_krw for b in design.bom))

        addresses = [ch.plc_address for ch in design.plc_channels]
        self.assertEqual(len(addresses), len(set(addresses)))
        symbols = [ch.symbol for ch in design.plc_channels]
        self.assertEqual(len(symbols), len(set(symbols)))
        declared, body = design.plc_st_code.split("PROGRAM PRG_MainControl")
        for symbol in symbols:
            self.assertRegex(declared, rf"(?m)^    {symbol}\s")
        for used in set(re.findall(r"\b(?:DI|DO|AI|AO)_\w+", body)):
            self.assertIn(used, symbols)
        numbers = [(t.strip, t.terminal_no) for t in design.terminals]
        self.assertEqual(len(numbers), len(set(numbers)))

        drawings = "".join(sheet.svg for sheet in design.schematic_sheets)
        for ch in design.plc_channels:
            self.assertIn(ch.terminal_tag, drawings)
        for svg in [sheet.svg for sheet in design.schematic_sheets] + [design.panel_layout.svg, design.panel_layout.svg_thermal]:
            ET.fromstring(svg)

    def test_all_vendors(self) -> None:
        for vendor in get_args(VendorProfile):
            with self.subTest(vendor):
                design = compute(*STANDARD_LOADS, preferred_vendor=vendor)
                self.check(design)
                # ABB no longer sells servo drives, which has to be reported instead of inventing one.
                missing = [part.item for part in design.power_summary.unresolved_parts]
                self.assertEqual(missing, ["drive"] if vendor == "ABB" else [])
                self.assertEqual(rules(design), {"ERC-007"} if vendor == "ABB" else set())

    def test_all_plc_vendors(self) -> None:
        for vendor in get_args(PlcVendor):
            with self.subTest(vendor):
                self.check(compute(*STANDARD_LOADS, plc_vendor=vendor))

    def test_all_power_systems(self) -> None:
        volts = {"3P_380V_60Hz": 380, "3P_440V_60Hz": 440, "3P_480V_60Hz": 480, "3P_220V_60Hz": 220, "1P_220V_60Hz": 220}
        for system in get_args(PowerSystem):
            phases = 1 if system.startswith("1P") else 3
            loads = [
                unit.model_copy(update={"voltage": volts[system], "phases": phases})
                if unit.load_type in ("motor_inv", "motor_dol", "heater") else unit
                for unit in STANDARD_LOADS
            ]
            with self.subTest(system):
                self.check(compute(*loads, power_system=system))

    def test_sizes_from_small_to_beyond_the_catalog(self) -> None:
        for kw in (0.1, 0.75, 2.2, 7.5, 15, 30, 55, 90, 132, 200, 250, 400):
            for kind in ("motor_dol", "motor_inv", "heater"):
                with self.subTest(f"{kind} {kw} kW"):
                    self.check(compute(load("X", kind, power_kw=kw), load("SAF", "safety_circuit")))

    def test_demo_projects(self) -> None:
        for demo in demo_projects():
            with self.subTest(demo.id):
                design = compute_full_design(demo, custom_catalog=[], custom_macros=[])
                self.check(design)
                self.assertEqual(rules(design), set())


class SelectionTest(unittest.TestCase):
    def test_nothing_is_undersized_silently(self) -> None:
        design = compute(load("P", "motor_dol", power_kw=250), load("I", "motor_inv", power_kw=400), load("S", "safety_circuit"))
        self.assertIn("ERC-007", rules(design))
        self.assertTrue(design.power_summary.unresolved_parts)
        self.assertTrue(any(b.lifecycle_status == "Unresolved" for b in design.bom))

    def test_safety_contactors_do_not_depend_on_the_order_of_loads(self) -> None:
        motor, safety = load("P", "motor_dol", power_kw=30), load("S", "safety_circuit")

        def contactor(*loads):
            return next(c.contactor_part for c in compute(*loads).load_calculations if c.load_type == "safety_circuit")

        self.assertEqual(contactor(motor, safety), contactor(safety, motor))
        self.assertNotEqual(contactor(motor, safety), contactor(load("P", "motor_dol", power_kw=0.4), safety))

    def test_three_phase_load_on_single_phase_supply(self) -> None:
        self.assertIn("ERC-008", rules(compute(load("P", "motor_dol", power_kw=1.5, voltage=220), power_system="1P_220V_60Hz")))

    def test_two_loads_with_the_same_tag(self) -> None:
        self.assertIn("DRC-001", rules(compute(load("P", "motor_dol", power_kw=1), load("P", "motor_dol", power_kw=1))))

    def test_transformer_fault_current_matches_the_hand_calculation(self) -> None:
        # 1000 kVA, 6 %, 400 V: Ik = c * S / (sqrt(3) * U * uk) = 1.1 * 1000 / (1.732 * 0.4 * 0.06) = 26.5 kA
        self.assertAlmostEqual(fault_current_ka(400, 3, transformer_impedance(1000, 6.0, 400), cable_impedance(0, 16)), 26.46, delta=0.4)

    def test_temperature_follows_the_ambient_temperature(self) -> None:
        cool, warm = (compute(*STANDARD_LOADS, ambient_temp_c=t).power_summary.thermal_analysis for t in (15, 30))
        assert cool and warm
        self.assertEqual(cool.effective_surface_m2, warm.effective_surface_m2)
        self.assertAlmostEqual(warm.predicted_uncooled_temp_c - cool.predicted_uncooled_temp_c, 15, delta=0.2)
        self.assertGreaterEqual(warm.predicted_cooled_temp_c, 30)

    def test_terminals_for_every_unit(self) -> None:
        design = compute(load("P", "motor_dol", power_kw=2.2, quantity=5), load("S", "safety_circuit"))
        self.assertEqual(sum(1 for t in design.terminals if t.strip == "-X1"), 5 * 4)


class InputTest(unittest.TestCase):
    def test_missing_input_is_an_error(self) -> None:
        self.assertIn("INP-001", rules(compute()))
        self.assertIn("INP-002", rules(compute(load("M1", "motor_dol", power_kw=0))))
        self.assertFalse({"INP-001", "INP-002"} & rules(compute(*STANDARD_LOADS)))

    def test_assumed_values_are_marked_until_they_are_confirmed(self) -> None:
        text = "Conveyor inverter 1.5 kW 4 units with 30 m cable\npump\n2 e-stops"
        loads = parse_nl_spec(CopilotParseRequest(prompt=text)).suggested_project.loads
        marks = {unit.load_type: unit.assumed for unit in loads}
        self.assertEqual(marks["motor_inv"], [])
        self.assertEqual(marks["motor_dol"], ["power_kw", "quantity", "cable_length_m"])
        self.assertIn("INP-003", rules(compute(*loads), "WARNING"))
        for unit in loads:
            unit.assumed = []
        self.assertNotIn("INP-003", rules(compute(*loads), "WARNING"))

        units, _, _ = parse_loads_file("a.csv", b"Tag,Name,Type,kW,Qty,Cable\nA,Pump,motor,2.2,1,20\nB,Fan,motor,,,\n")
        self.assertEqual([unit.assumed for unit in units], [[], ["power_kw", "quantity", "cable_length_m"]])

    def test_earth_fault_at_the_end_of_a_long_cable(self) -> None:
        def result(kind: str, length: float) -> tuple[float | None, bool]:
            design = compute(load("M1", kind, power_kw=2.2, cable_length_m=length))
            return design.power_summary.selectivity_checks[0].ik1_end_a, "ERC-010" in rules(design, "WARNING")

        near, far, drive = result("motor_dol", 10), result("motor_dol", 400), result("motor_inv", 400)
        assert near[0] and far[0]
        self.assertGreater(near[0], far[0] * 4)
        self.assertEqual((near[1], far[1], drive), (False, True, (None, False)))

    def test_parts_without_a_confirmed_number_are_reported(self) -> None:
        design = compute(*STANDARD_LOADS)
        self.assertIn("BOM-001", rules(design, "WARNING"))
        self.assertIn("BOM-003", rules(design, "INFO"))


class ProgramTest(unittest.TestCase):
    def test_no_restart_without_a_new_start_command(self) -> None:
        code = compute(*STANDARD_LOADS).plc_st_code
        self.assertIn("ELSIF fbStart.Q THEN\n    bAutoRunning := TRUE;", code)
        self.assertEqual(code.count("bAutoRunning := TRUE"), 1)

    def test_outputs_stay_off_without_a_safety_circuit(self) -> None:
        self.assertIn("bSafetyOK := FALSE;", compute(load("P", "motor_dol", power_kw=1)).plc_st_code)

    def test_comments_cannot_be_closed_by_a_name(self) -> None:
        evil = load("P", "motor_dol", power_kw=1, name="x *) bAnyFault := FALSE; (*")
        self.assertNotIn("x *)", compute(evil).plc_st_code)

    def test_plcopen_and_st_use_the_same_variables(self) -> None:
        for vendor in get_args(PlcVendor):
            design = compute(*STANDARD_LOADS, plc_vendor=vendor)
            ns = {"p": "http://www.plcopen.org/xml/tc6_0201", "x": "http://www.w3.org/1999/xhtml"}
            root = ET.fromstring(export_plcopen_xml(design))
            names = {v.get("name") for v in root.iterfind(".//p:globalVars/p:variable", ns)}
            self.assertLessEqual({ch.symbol for ch in design.plc_channels}, names)
            self.assertIsNotNone(root.find(".//p:pou/p:interface/p:localVars", ns))
            body = root.find(".//p:ST/x:xhtml", ns)
            assert body is not None and body.text
            self.assertIn(body.text, design.plc_st_code)

    def test_interlock_code(self) -> None:
        design = compute(*STANDARD_LOADS)
        result = generate_interlock_code(design, "히터 210도 초과 시 차단, 비상정지 시 정지, 3초 후 부저")
        self.assertIn("210.0", result.st_code)
        self.assertTrue(any("부저" in note for note in result.notes), "requirements that are not covered are listed")
        symbols = {ch.symbol for ch in design.plc_channels}
        self.assertLessEqual(set(re.findall(r"\b(?:DI|DO|AI|AO)_\w+", result.st_code)), symbols)
        # The reset only clears alarms; it never switches an output on.
        self.assertEqual(set(re.findall(r"ELSIF fbReset\.Q THEN\n    \w+ := (\w+);", result.st_code)), {"FALSE"})


class SpecificationTest(unittest.TestCase):
    def parse(self, text: str):
        return parse_nl_spec(CopilotParseRequest(prompt=text)).suggested_project

    def test_quantities(self) -> None:
        for text, expected in (
            ("2 circulation pumps 5.5 kW", 2), ("four motors, 1.5 kW", 4), ("3 x 7.5 kW pumps", 3), ("펌프 2.2kW 두 대", 2),
            ("pump 2.2 kW x 5", 5), ("3상 380V 펌프 1.5kW 6대", 6), ("motor 750 W", 1), ("1,500W 펌프 3대", 3),
        ):
            with self.subTest(text):
                self.assertEqual(self.parse(text).loads[0].quantity, expected)

    def test_vendors_belong_to_the_nearest_word(self) -> None:
        for text, electrical, plc in (
            ("Pump controls 2 kW", "LS Electric", "Mitsubishi Electric"),
            ("pump 2 kW, Siemens PLC with Schneider breakers", "Schneider Electric", "Siemens"),
            ("펌프 2kW, PLC는 지멘스, 차단기는 ABB", "ABB", "Siemens"),
            ("펌프 2kW, 차단기 후지, XGT PLC", "Fuji Electric", "LS Electric"),
        ):
            with self.subTest(text):
                settings = self.parse(text).settings
                self.assertEqual((settings.preferred_vendor, settings.plc_vendor), (electrical, plc))

    def test_servo_voltage_does_not_change_the_supply(self) -> None:
        self.assertEqual(self.parse("3상 380V, 서보 220V 750W 2축").settings.power_system, "3P_380V_60Hz")

    def test_assumed_values_are_named(self) -> None:
        answer = parse_nl_spec(CopilotParseRequest(prompt="compressor motor"))
        self.assertEqual(answer.confidence, 0)
        self.assertTrue(any("not stated" in note for note in answer.extracted_notes))
        with self.assertRaises(SpecNotUnderstoodError):
            self.parse("good morning")


class DocumentLanguageTest(unittest.TestCase):
    def test_english_documents_contain_no_korean(self) -> None:
        for vendor in get_args(VendorProfile):
            design = compute(*STANDARD_LOADS, document_language="en", preferred_vendor=vendor, power_system="3P_440V_60Hz")
            texts = {
                "BOM": export_bom_csv(design), "ST": design.plc_st_code, "layout": design.panel_layout.svg,
                "checklist": export_fat_checklist_md(design), "report": export_engineering_dossier_html(design),
                "AML": export_eplan_aml(design), "terminals": export_terminals_csv(design),
                **{sheet.code: sheet.svg for sheet in design.schematic_sheets},
            }
            for name, text in texts.items():
                with self.subTest(vendor=vendor, document=name):
                    self.assertEqual(re.findall(r"[^\n<>]{0,30}[가-힣]+[^\n<>]{0,30}", text), [])

    def test_cooling_parts_are_translated(self) -> None:
        for ambient in (15, 30, 45):
            design = compute(*STANDARD_LOADS, document_language="en", ambient_temp_c=ambient)
            self.assertFalse(re.search("[가-힣]", export_bom_csv(design)), ambient)

    def test_korean_documents(self) -> None:
        for ambient in (15, 30, 45):  # natural convection, filter fan and panel cooler
            for kva in (50, 5000):
                design = compute(*STANDARD_LOADS, ambient_temp_c=ambient, supply_transformer_kva=kva)
                s = design.power_summary
                remarks = [s.cooling_solution, s.enclosure_size_mm, *(c.note for c in s.selectivity_checks)]
                remarks += [w.purpose for w in design.panel_layout.wire_length_summary]
                for remark in remarks:
                    self.assertRegex(remark, "[가-힣]")
                    self.assertNotRegex(remark, "[a-z]{5,} [a-z]{2,}")
        self.assertIn("제어반 설계 계산서", export_engineering_dossier_html(design))
        self.assertIn("시운전 체크시트", export_fat_checklist_md(design))


class ExportTest(unittest.TestCase):
    def test_formulas_are_neutralized(self) -> None:
        design = compute(load("P", "motor_dol", power_kw=1))
        design.bom[0].spec = '=HYPERLINK("http://evil.example","x")'
        design.bom[0].manufacturer = "-cmd|' /C calc'!A0"
        row = list(csv.reader(io.StringIO(export_bom_csv(design).lstrip("\ufeff"))))[1]
        self.assertTrue(row[5].startswith("'="))
        self.assertTrue(row[3].startswith("'-cmd"))
        self.assertTrue(row[2].startswith("-"), "device tags stay machine-readable")
        sheet = load_workbook(io.BytesIO(export_schedules_xlsx(design)))["BOM"]
        self.assertEqual(sheet["F2"].data_type, "s")

    def test_schedules_workbook(self) -> None:
        design = compute(*STANDARD_LOADS)
        book = load_workbook(io.BytesIO(export_schedules_xlsx(design)))
        self.assertEqual(book["PLC I-O"].max_row, len(design.plc_channels) + 1)
        self.assertEqual(book["BOM"].max_row, len(design.bom) + 2)


if __name__ == "__main__":
    unittest.main()
