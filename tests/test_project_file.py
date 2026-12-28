"""Project files: what is written, what comes back, and that a damaged or foreign file is refused with a reason."""

from __future__ import annotations

import json
import unittest

from backend.main import compute_full_design
from backend.models import CustomCatalogItem, LoadUnit, Project, ProjectSettings
from backend.project_file import ProjectFileError, missing_company_parts, read_project_file, write_project_file

PART = CustomCatalogItem(id="c1", category="MCCB", manufacturer="사내", part_number="CO-MCCB-15", rated_value=15, icu_ka=50, spec="사내 표준", unit_price_krw=123456)


def sample() -> Project:
    pump = LoadUnit(id="l1", tag="PUMP_01", name="급수 펌프", load_type="motor_dol", power_kw=2.2, quantity=2, notes="[가정] 역률")
    return Project(
        id="PRJ-F1", tenant_id="ORG-SECRET", name="라인 3 제어반", client="고객사", settings=ProjectSettings(ambient_temp_c=40, feeder_sq_mm2=16),
        loads=[pump], layout_overrides={"-Q0": {"x_mm": 80.0, "y_mm": 70.0}},
    )


def file_with(**changes: object) -> bytes:
    content = json.loads(write_project_file(sample(), [], "1.0"))
    for path, value in changes.items():
        target = content
        *parents, last = path.split("__")
        for key in parents:
            target = target[int(key) if key.isdigit() else key]
        target[last] = value
    return json.dumps(content).encode()


class ProjectFileTest(unittest.TestCase):
    def test_everything_entered_comes_back(self) -> None:
        project = sample()
        text = write_project_file(project, compute_full_design(project, [PART], []).bom, "1.0")
        for private in ("ORG-SECRET", "updated_at", "123456"):
            self.assertNotIn(private, text)
        for data in (text.encode(), b"\xef\xbb\xbf" + text.encode()):  # an editor may have added the byte order mark
            back = read_project_file(data)
            skip = {"tenant_id", "updated_at"}
            self.assertEqual(back.project.model_dump(exclude=skip), project.model_dump(exclude=skip))
        self.assertEqual(missing_company_parts(back, []), ["사내 CO-MCCB-15"])
        self.assertEqual(missing_company_parts(back, [PART]), [])

    def test_unusable_files_are_refused(self) -> None:
        for data, reason in (
            (b"", "아닙니다"), (b"PK\x03\x04", "아닙니다"), (b"[]", "아닙니다"), (b'{"format": "other", "version": 1}', "아닙니다"),
            (b"[" * 200_000, "아닙니다"), (file_with(version=2), "업데이트"), (file_with(project__loads__0__power_kw=-5), "loads.0.power_kw"),
            (file_with(project__loads__0__power_kw=float("nan")), "loads.0.power_kw"), (file_with(project__settings__plc_vendor="X"), "plc_vendor"),
            (file_with(project__layout_overrides={"-Q0": {"x_mm": float("inf")}}), "layout_overrides"), (file_with(project=None), "project"),
        ):
            with self.assertRaisesRegex(ProjectFileError, reason, msg=data[:60]):
                read_project_file(data)


if __name__ == "__main__":
    unittest.main()
