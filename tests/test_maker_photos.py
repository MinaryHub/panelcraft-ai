"""Photos from the manufacturers' sites: which part gets which picture, and that only those sites are contacted."""

from __future__ import annotations

import json
import re
import tempfile
import unittest
from functools import partial
from pathlib import Path
from unittest import mock
from urllib.parse import urlsplit

from backend import main, maker_photos, storage
from backend.exporters import export_engineering_dossier_html
from backend.maker_photos import MAKER_PHOTOS, PhotoUnavailable, download, fetch_all, find
from backend.models import LoadUnit, MakerPhotosRequest, PartName, Project, ProjectSettings

JPG = b"\xff\xd8\xff\xe0picture"


class AddressTableTest(unittest.TestCase):
    def test_addresses_and_patterns_are_usable(self) -> None:
        for p in MAKER_PHOTOS:
            re.compile(p.parts)
            for url in (p.image, p.page):
                self.assertEqual(urlsplit(url).scheme, "https", url)
                self.assertNotRegex(url, r"[\s{}<>\"]")

    def test_exact_photos_are_for_one_part_number_only(self) -> None:
        for p in MAKER_PHOTOS:
            if not p.shows:
                self.assertIsNone(re.search(r"\\[dw]|(?<!\\)[(\[+*]", p.parts), p.parts)

    def test_series_limits(self) -> None:
        def shows(maker: str, part: str) -> str | None:
            found = find(maker, part)
            return found.shows if found else None

        self.assertEqual(shows("ls electric", " xgi-cpuun "), "")
        self.assertEqual(shows("LS Electric", "ABS53c/30"), "Metasol MCCB")
        self.assertEqual(shows("Schneider Electric", "LRD22"), "LRD16")
        self.assertEqual(shows("Schneider Electric", "LRD3359"), "LRD3322")
        self.assertEqual(shows("LS Electric", "MT-32/3K 4~6A"), "Metasol MT")
        self.assertEqual(shows("Rittal", "Rittal VX 8806.000"), "")
        self.assertEqual(shows("Rittal", "Rittal VX 8005.000"), "VX25")
        self.assertEqual(shows("Omron", "J7KN-40 24D"), "J7KN-24")
        # No such product, no picture of it, another maker, another kind of product: no picture
        for maker, part in (
            ("Omron", "J7TKN-B-14"), ("Schneider Electric", "LRD340"), ("Schneider Electric", "TeSys LRD (설정 72.0A)"), ("Omron", "J7KN-50 24D"), ("Omron", "3G3MX2-A40220-E"),
            ("Schneider Electric", "ATV320U0220N4C"), ("Mitsubishi Electric", "NF400-SW 3P 300A"),
            ("Siemens", "XGI-CPUUN"), ("LS Electric", "XGI-D24A"), ("LS Electric", "XGI-CPUUN-2"),
        ):
            self.assertIsNone(find(maker, part), part)


class DownloadTest(unittest.TestCase):
    def test_only_the_listed_hosts(self) -> None:
        with mock.patch("urllib.request.OpenerDirector.open", side_effect=AssertionError("contacted")):
            for url in ("http://www.rittal.com/a.jpg", "https://example.com/a.jpg", "https://www.rittal.com:8443/a", "https://www.rittal.com@example.com/a", "file:///etc/passwd"):
                with self.assertRaises(PhotoUnavailable):
                    download(url)
        redirect = maker_photos._StayOnKnownHosts().redirect_request
        with self.assertRaises(PhotoUnavailable):
            redirect(mock.Mock(), None, 302, "", {}, "http://169.254.169.254/latest")

    def test_each_address_once_and_failures_left_out(self) -> None:
        good, bad = find("LS Electric", "XGI-CPUUN"), find("LS Electric", "XGP-ACF2")
        asked: list[str] = []

        def fetch(url: str) -> bytes:
            asked.append(url)
            if url == bad.image:
                raise PhotoUnavailable("404")
            return JPG

        self.assertEqual(fetch_all([good, bad, good], fetch), {good.image: JPG})
        self.assertEqual(sorted(asked), sorted([good.image, bad.image]))


class FillTest(unittest.TestCase):
    def test_saved_with_source_and_shown_in_the_report(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / "photos.db"
            storage.init_db(db)
            tenant = storage.list_tenants(db_path=db)[0].id
            save, current = partial(storage.save_part_photo, db_path=db), partial(storage.current_photos, db_path=db)
            own = save(tenant, "LS Electric", "ABS53c/15", "image/jpeg", b"own", uploaded_by="me")
            parts = [("LS Electric", "ABS53c/15"), ("LS Electric", "ABS53c/20"), ("LS Electric", "XGI-CPUUN"), ("LS Electric", "XGP-ACF2")]
            page = find("LS Electric", "XGP-ACF2").image

            def fetched(photos: object) -> dict[str, bytes]:
                return {p.image: b"<html>moved</html>" if p.image == page else JPG for p in photos}  # type: ignore[attr-defined]

            with (
                mock.patch.object(main, "current_photos", current), mock.patch.object(main, "save_part_photo", save),
                mock.patch.object(main, "record_audit_log"), mock.patch.object(maker_photos, "fetch_all", fetched),
            ):
                request = MakerPhotosRequest(tenant_id=tenant, parts=[PartName(manufacturer=m, part_number=p) for m, p in parts])
                result = main.api_fetch_maker_photos(request, None)
                self.assertEqual([(p.part_number, p.shows) for p in result.saved], [("ABS53c/20", "Metasol MCCB"), ("XGI-CPUUN", "")])
                self.assertEqual([p.part_number for p in result.failed], ["XGP-ACF2"])  # a web page is not a photo
                photos = current(tenant)
                self.assertEqual(photos[storage.part_key("LS Electric", "ABS53c/15")].id, own.id)

                motor = LoadUnit(id="m", tag="M", name="펌프", load_type="motor_dol", power_kw=5.5, voltage=380, phases=3, quantity=1)
                design = main.compute_full_design(Project(id="P", name="시험", tenant_id=tenant, loads=[motor], settings=ProjectSettings(plc_vendor="LS Electric")), [], [])
            lines = {b.part_number: b for b in design.bom if b.photo_id}
            self.assertEqual(lines["XGI-CPUUN"].photo_shows, "")
            self.assertTrue(lines["XGI-CPUUN"].photo_page.startswith("https://sol.ls-electric.com/"))
            series = [b for b in lines.values() if b.photo_shows]
            for b in series:
                b.photo_shows += "<i>"
            report = export_engineering_dossier_html(design, {b.photo_id: ("image/jpeg", JPG) for b in lines.values()})
            self.assertIn("© LS Electric", report)
            self.assertNotIn("<i>", report)
            self.assertEqual("시리즈 대표<br>" in report, bool(series))
            json.dumps(design.model_dump(mode="json"))


if __name__ == "__main__":
    unittest.main()
