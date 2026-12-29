"""Product photos: storage, permissions, the pictures of the manufacturers, and the printed report."""

from __future__ import annotations

import io
import re
import unittest
import zipfile
from collections.abc import Iterable
from unittest import mock
from urllib.parse import urlsplit

from backend import maker_photos
from backend.maker_photos import MAKER_PHOTOS, MakerPhoto, PhotoUnavailable, download, fetch_all, find
from tests.support import ApiTestCase, ServerTestCase, load, project

JPG = b"\xff\xd8\xff\xe0picture"
PNG = b"\x89PNG\r\n\x1a\npicture"


def shows(maker: str, part: str) -> str | None:
    found = find(maker, part)
    return found.shows if found else None


class AddressTableTest(unittest.TestCase):
    def test_addresses_and_patterns_are_usable(self) -> None:
        for photo in MAKER_PHOTOS:
            re.compile(photo.parts)
            for url in (photo.image, photo.page):
                self.assertEqual(urlsplit(url).scheme, "https", url)
                self.assertNotRegex(url, r"[\s{}<>\"]")

    def test_an_exact_photo_is_for_one_part_number_only(self) -> None:
        for photo in MAKER_PHOTOS:
            if not photo.shows:
                self.assertIsNone(re.search(r"\\[dw]|(?<!\\)\(|\[|\+|\*", photo.parts), photo.parts)

    def test_series_have_limits(self) -> None:
        self.assertEqual(shows("ls electric", " xgi-cpuun "), "")
        self.assertEqual(shows("LS Electric", "ABS53c/30"), "Metasol MCCB")
        self.assertEqual(shows("LS Electric", "MT-32/3K 6~9A"), "Metasol MT")
        for maker, part in (
            ("Omron", "J7KC-50-11 DC24V"), ("Omron", "3G3MX2-A40220-E"), ("Schneider Electric", "ATV320U0220N4C"),
            ("Mitsubishi Electric", "NF400-SV 3P 300A"), ("Siemens", "XGI-CPUUN"), ("LS Electric", "XGI-D24A"),
            ("Schneider Electric", "Overload relay class 10A, 7.5A"),
        ):
            self.assertIsNone(find(maker, part), part)


class DownloadTest(unittest.TestCase):
    def test_only_listed_sites_are_contacted(self) -> None:
        with mock.patch("urllib.request.OpenerDirector.open", side_effect=AssertionError("contacted")):
            for url in (
                "http://www.rittal.com/a.jpg", "https://example.com/a.jpg", "https://www.rittal.com:8443/a",
                "https://www.rittal.com@example.com/a", "file:///etc/passwd",
            ):
                with self.subTest(url), self.assertRaises(PhotoUnavailable):
                    download(url)
        with self.assertRaises(PhotoUnavailable):
            maker_photos._StayOnKnownHosts().redirect_request(mock.Mock(), None, 302, "", {}, "http://169.254.169.254/latest")

    def test_each_address_is_fetched_once_and_failures_are_left_out(self) -> None:
        good, bad = find("LS Electric", "XGI-CPUUN"), find("LS Electric", "XGP-ACF2")
        assert good and bad
        asked: list[str] = []

        def fetch(url: str) -> bytes:
            asked.append(url)
            if url == bad.image:
                raise PhotoUnavailable("404")
            return JPG

        self.assertEqual(fetch_all([good, bad, good], fetch), {good.image: JPG})
        self.assertEqual(sorted(asked), sorted([good.image, bad.image]))


class PhotoApiTest(ApiTestCase):
    def test_a_photo_is_stored_replaced_and_deleted(self) -> None:
        client = self.local_client()

        def upload(content: bytes, part: str = "ABS50c 3P 30A") -> object:
            data = {"manufacturer": "LS Electric", "part_number": part}
            return client.post("/api/parts/photos", data=data, files={"file": ("x.svg", content)})

        first = upload(JPG)
        self.assertEqual(first.status_code, 201, first.text)
        second = upload(PNG, " abs50C  3p 30a").json()
        listed = client.get("/api/parts/photos").json()
        self.assertEqual([p["id"] for p in listed], [second["id"]])
        self.assertNotEqual(first.json()["id"], second["id"])

        picture = client.get(f"/api/parts/photos/{second['id']}")
        self.assertEqual((picture.headers["content-type"], picture.content), ("image/png", PNG))
        self.assertEqual(client.get(f"/api/parts/photos/{first.json()['id']}").status_code, 404)

        self.assertEqual(upload(b"<svg onload=alert(1)>").status_code, 415)
        self.assertEqual(upload(JPG + bytes(maker_photos.MAX_BYTES)).status_code, 413)

        self.assertEqual(client.delete(f"/api/parts/photos/{second['id']}").status_code, 200)
        self.assertEqual(client.get("/api/parts/photos").json(), [])

    def test_maker_photos_fill_the_gaps_and_appear_in_the_report(self) -> None:
        client = self.local_client()
        panel = project(load("M1", "motor_dol", power_kw=5.5), project_id="PRJ-PHOTO", plc_vendor="LS Electric", document_language="en")
        design = client.post("/api/projects", json=panel.model_dump()).json()
        parts = {b["part_number"]: b["manufacturer"] for b in design["bom"]}
        breaker = next(p for p in parts if p.startswith("ABS"))
        own = client.post("/api/parts/photos", data={"manufacturer": "LS Electric", "part_number": breaker}, files={"file": ("a.png", PNG)}).json()
        moved = find("LS Electric", "XGP-ACF2")
        assert moved

        def received(photos: Iterable[MakerPhoto]) -> dict[str, bytes]:
            return {p.image: b"<html>moved</html>" if p.image == moved.image else JPG for p in photos}

        wanted = [{"manufacturer": m, "part_number": p} for p, m in parts.items()] + [{"manufacturer": "LS Electric", "part_number": "XGP-ACF2"}]
        with mock.patch.object(maker_photos, "fetch_all", received):
            answer = client.post("/api/parts/photos/makers", json={"parts": wanted})
        self.assertEqual(answer.status_code, 200, answer.text)
        result = answer.json()
        self.assertIn("XGI-CPUUN", [p["part_number"] for p in result["saved"]])
        self.assertEqual([p["part_number"] for p in result["failed"]], ["XGP-ACF2"])  # a web page is not a photo
        photos = {p["part_number"]: p for p in client.get("/api/parts/photos").json()}
        self.assertEqual(photos[breaker]["id"], own["id"])

        report = client.get("/api/projects/PRJ-PHOTO/export/dossier_html").text
        self.assertIn("data:image/jpeg;base64,", report)
        self.assertIn("© LS Electric", report)
        self.assertIn("Series photo: ", report)
        with zipfile.ZipFile(io.BytesIO(client.get("/api/projects/PRJ-PHOTO/export/package_zip").content)) as archive:
            self.assertIn("data:image/png;base64,", archive.read("DOCS/PRJ-PHOTO_Engineering_Report.html").decode())


class PhotoAccessTest(ServerTestCase):
    def test_organizations_do_not_see_each_other(self) -> None:
        ann, bob = self.sign_up("ann@a.example", "A"), self.sign_up("bob@b.example", "B")
        data = {"manufacturer": "LS Electric", "part_number": "X"}
        photo = ann.post("/api/parts/photos", data=data, files={"file": ("a.jpg", JPG)}).json()
        self.assertEqual(bob.get("/api/parts/photos").json(), [])
        self.assertEqual(bob.get(f"/api/parts/photos/{photo['id']}").status_code, 404)
        self.assertEqual(bob.delete(f"/api/parts/photos/{photo['id']}").status_code, 404)
        home = ann.get("/api/auth/me").json()["user"]["tenant_id"]
        self.assertEqual(bob.post("/api/parts/photos", data={**data, "tenant_id": home}, files={"file": ("a.jpg", JPG)}).status_code, 403)

        viewer = self.add_member(ann, "view@a.example", "viewer")
        self.assertEqual(viewer.get(f"/api/parts/photos/{photo['id']}").content, JPG)
        self.assertEqual(viewer.post("/api/parts/photos", data=data, files={"file": ("a.jpg", JPG)}).status_code, 403)
        self.assertEqual(viewer.post("/api/parts/photos/makers", json={"parts": []}).status_code, 403)


if __name__ == "__main__":
    unittest.main()
