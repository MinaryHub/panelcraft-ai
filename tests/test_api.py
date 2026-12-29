"""Sign-in, permissions, isolation between organizations, and the REST API."""

from __future__ import annotations

import base64
import io
import os
import sqlite3
import unittest
import zipfile
from contextlib import closing
from pathlib import Path
from unittest import mock

from backend import config
from backend.models import MAX_LOADS
from backend.security import encode_token
from tests.support import PASSWORD, TEST_DATABASE_URL, ApiTestCase, ServerTestCase


class LocalWorkspaceTest(ApiTestCase):
    def test_only_the_local_computer_works_without_sign_in(self) -> None:
        self.assertEqual(self.local_client().get("/api/projects").status_code, 200)
        self.assertEqual(self.client().get("/api/projects").status_code, 401)
        # A proxy, another website and DNS rebinding also connect from the loopback address.
        for headers in (
            {"X-Forwarded-For": "203.0.113.9"},
            {"Origin": "https://evil.example"},
            {"Sec-Fetch-Site": "cross-site"},
            {"Host": "evil.example"},
        ):
            with self.subTest(headers):
                self.assertEqual(self.local_client().get("/api/projects", headers=headers).status_code, 401)

    def test_demo_accounts_do_not_work_over_the_network(self) -> None:
        from backend.seeds import DEMO_ACCOUNTS

        account = DEMO_ACCOUNTS[0]
        email, password = (account["email"], account["password"]) if isinstance(account, dict) else (account[0], account[1])
        body = {"email": email, "password": password}
        self.assertEqual(self.local_client().post("/api/auth/login", json=body).status_code, 200)
        self.assertEqual(self.client().post("/api/auth/login", json=body).status_code, 403)

    def test_health_and_page_are_public_and_hardened(self) -> None:
        client = self.client()
        self.assertEqual(client.get("/api/health").json()["status"], "ok")
        page = client.get("/")
        self.assertEqual(page.status_code, 200)
        self.assertIn("script-src 'self'", page.headers["content-security-policy"])
        self.assertEqual(page.headers["x-content-type-options"], "nosniff")


class AccountTest(ServerTestCase):
    def test_every_route_but_sign_in_needs_an_account(self) -> None:
        public = {"/api/health", "/api/auth/login", "/api/auth/register", "/api/auth/me"}
        client = self.local_client()  # the local computer is no exception on a server
        checked = 0
        for path, methods in self.app.openapi()["paths"].items():
            if path in public or not path.startswith(("/api", "/mcp")):
                continue
            url = path.replace("{", "").replace("}", "")
            for method in methods:
                with self.subTest(f"{method} {path}"):
                    self.assertEqual(client.request(method, url).status_code, 401)
                    checked += 1
        self.assertGreater(checked, 35)

    def test_sign_up_cannot_choose_role_or_organization(self) -> None:
        body = {"email": "x@a.example", "password": PASSWORD, "full_name": "X", "organization_name": "A"}
        for extra in ({"role": "admin"}, {"tenant_id": config.DEFAULT_TENANT_ID}):
            self.assertEqual(self.client().post("/api/auth/register", json={**body, **extra}).status_code, 422)

    def test_forged_and_revoked_tokens_are_refused(self) -> None:
        owner = self.sign_up("owner@a.example", "A")
        user_id = owner.get("/api/auth/me").json()["user"]["id"]
        forged = encode_token({"sub": user_id, "ver": 0}, "panelcraft-dev-secret-change-me-in-production", 3600)
        self.assertEqual(self.client().get("/api/projects", headers={"Authorization": f"Bearer {forged}"}).status_code, 401)

        other_session = self.sign_in("owner@a.example")
        change = owner.post("/api/auth/password", json={"current_password": PASSWORD, "new_password": "another-long-password"})
        self.assertEqual(change.status_code, 200)
        self.assertEqual(other_session.get("/api/projects").status_code, 401)

    def test_role_changes_and_disabled_accounts_take_effect_at_once(self) -> None:
        owner = self.sign_up("owner@a.example", "A")
        member = self.add_member(owner, "dana@a.example", "designer")
        member_id = member.get("/api/auth/me").json()["user"]["id"]
        own = member.get("/api/projects").json()[0]
        self.assertEqual(member.post("/api/projects", json=own).status_code, 200)
        self.assertEqual(owner.patch(f"/api/auth/users/{member_id}", json={"role": "viewer"}).status_code, 200)
        self.assertIn(member.post("/api/projects", json=own).status_code, (401, 403))
        self.assertEqual(owner.patch(f"/api/auth/users/{member_id}", json={"role": "viewer", "is_active": False}).status_code, 200)
        self.assertEqual(member.get("/api/projects").status_code, 401)

    def test_the_last_administrator_cannot_be_removed(self) -> None:
        owner = self.sign_up("owner@a.example", "A")
        owner_id = owner.get("/api/auth/me").json()["user"]["id"]
        self.assertEqual(owner.patch(f"/api/auth/users/{owner_id}", json={"role": "viewer"}).status_code, 409)

    def test_the_platform_administrator_is_protected_from_organization_administrators(self) -> None:
        owner = self.sign_up("owner@a.example", "A")
        address = "Operator@Platform.example"
        with mock.patch.dict(os.environ, {"PANELCRAFT_PLATFORM_ADMINS": address}):
            body = {"email": address.lower(), "password": PASSWORD, "full_name": "Operator"}
            self.assertEqual(owner.post("/api/auth/users", json={**body, "role": "admin"}).status_code, 403)
            self.assertEqual(self.client().post("/api/auth/register", json={**body, "organization_name": "B"}).status_code, 403)
        member = self.add_member(owner, address.lower(), "admin")
        with mock.patch.dict(os.environ, {"PANELCRAFT_PLATFORM_ADMINS": address}):
            url = f"/api/auth/users/{member.get('/api/auth/me').json()['user']['id']}"
            self.assertEqual(owner.patch(url, json={"role": "viewer", "is_active": False}).status_code, 403)
            self.assertEqual(member.patch(url, json={"role": "designer"}).status_code, 200)

    def test_repeated_wrong_passwords_are_slowed_down(self) -> None:
        self.sign_up("owner@a.example", "A")
        body = {"email": "owner@a.example", "password": "wrong"}
        codes = [self.client().post("/api/auth/login", json=body).status_code for _ in range(15)]
        self.assertEqual(codes[0], 401)
        self.assertEqual(codes[-1], 429)


class IsolationTest(ServerTestCase):
    """Organization B must not see or change anything of organization A."""

    def setUp(self) -> None:
        super().setUp()
        self.a = self.sign_up("owner@a.example", "Company A")
        self.b = self.sign_up("owner@b.example", "Company B")
        self.a_project = self.a.get("/api/projects").json()[0]
        self.a_tenant = self.a_project["tenant_id"]

    def test_listings_and_tenant_parameter(self) -> None:
        self.assertNotIn(self.a_project["id"], [p["id"] for p in self.b.get("/api/projects").json()])
        self.assertEqual(len(self.b.get("/api/tenants").json()), 1)
        for path in ("/api/projects", "/api/audit", "/api/catalog/custom", "/api/macros/custom", "/api/llm/config", "/api/auth/users"):
            with self.subTest(path):
                self.assertEqual(self.b.get(path, params={"tenant_id": self.a_tenant}).status_code, 403)

    def test_project_routes(self) -> None:
        base = f"/api/projects/{self.a_project['id']}"
        for method, path, body in (
            ("GET", "/design", None), ("GET", "/revisions", None), ("GET", "/export/bom_csv", None), ("DELETE", "", None),
            ("POST", "/layout/reset", None), ("POST", "/macros/MACRO-PUMP-DOL", None),
            ("POST", "/revisions", {"version_tag": "X"}), ("POST", "/copilot/interlock", {"requirement_text": "x"}),
        ):
            with self.subTest(path):
                self.assertEqual(self.b.request(method, base + path, json=body).status_code, 404)

    def test_a_project_cannot_be_taken_over_by_its_id(self) -> None:
        stolen = {**self.a_project, "tenant_id": self.b.get("/api/tenants").json()[0]["id"], "name": "stolen"}
        self.assertEqual(self.b.post("/api/projects", json=stolen).status_code, 409)
        self.assertEqual(self.a.get("/api/projects").json()[0]["name"], self.a_project["name"])

    def test_library_items_cannot_be_deleted_or_overwritten(self) -> None:
        macro = {"macro_code": "M1", "eplan_file": "A.ema", "target_load_type": "motor_inv", "name": "A"}
        saved = self.a.post("/api/macros/custom", json=macro).json()
        self.assertEqual(self.b.delete(f"/api/macros/custom/{saved['id']}").status_code, 404)
        self.assertEqual(self.b.post("/api/macros/custom", json={**macro, "id": saved["id"], "name": "B"}).status_code, 409)
        self.assertEqual(self.a.get("/api/macros/custom").json()[0]["name"], "A")

    def test_mcp_has_the_same_borders(self) -> None:
        def call(client, name: str, **arguments):
            body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": arguments}}
            return client.post("/mcp", json=body).json()["result"]

        self.assertTrue(call(self.b, "get_panel_design_summary", project_id=self.a_project["id"])["isError"])
        self.assertTrue(call(self.b, "list_projects", tenant_id=self.a_tenant)["isError"])
        self.assertTrue(call(self.b, "create_project_from_rfp", spec_text="펌프 2.2kW 1대", tenant_id=self.a_tenant)["isError"])
        self.assertEqual(len(call(self.b, "list_tenants")["structuredContent"]["tenants"]), 1)
        self.assertFalse(call(self.a, "get_panel_design_summary", project_id=self.a_project["id"])["isError"])


class SettingsTest(ServerTestCase):
    def test_llm_key_is_never_returned_and_stays_with_its_address(self) -> None:
        owner = self.sign_up("owner@a.example", "A")
        config_body = {"provider": "openai_compat", "base_url": "https://1.1.1.1/v1", "model": "m", "api_key": "sk-secret-value"}
        saved = owner.post("/api/llm/config", json=config_body)
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertNotIn("sk-secret-value", saved.text + owner.get("/api/llm/config").text)
        self.assertTrue(saved.json()["has_api_key"])
        moved = {**saved.json(), "base_url": "https://8.8.8.8/v1"}
        self.assertEqual(owner.post("/api/llm/config", json=moved).status_code, 400)
        self.assertEqual(self.add_member(owner, "v@a.example", "viewer").post("/api/llm/config", json=config_body).status_code, 403)

    def test_llm_address_cannot_reach_the_server_network(self) -> None:
        owner = self.sign_up("owner@a.example", "A")
        for address in ("http://127.0.0.1:8000", "http://169.254.169.254/latest", "http://10.0.0.5", "file:///etc/passwd", "http://[::1]/"):
            with self.subTest(address):
                body = {"provider": "openai_compat", "base_url": address, "model": "m", "api_key": "k"}
                self.assertEqual(owner.post("/api/llm/config", json=body).status_code, 400)

    def test_only_a_platform_administrator_changes_the_update_source(self) -> None:
        owner = self.sign_up("owner@a.example", "A")
        self.assertEqual(owner.post("/api/update/config", json={"github_repo": "x/y"}).status_code, 403)


class ProjectApiTest(ApiTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.http = self.local_client()
        self.project = next(p for p in self.http.get("/api/projects").json() if p["id"] == "PRJ-BAT01")
        self.base = "/api/projects/PRJ-BAT01"

    def test_concurrent_changes_are_reported(self) -> None:
        stamp = self.project["updated_at"]
        first = self.http.post("/api/projects", json=self.project, headers={"If-Match": f'"{stamp}"'})
        self.assertEqual(first.status_code, 200)
        self.assertNotEqual(first.json()["project"]["updated_at"], stamp)
        self.assertEqual(self.http.post("/api/projects", json=self.project, headers={"If-Match": f'"{stamp}"'}).status_code, 409)

    def test_saving_does_not_bring_a_deleted_project_back(self) -> None:
        self.assertEqual(self.http.delete(self.base).status_code, 200)
        answer = self.http.post("/api/projects", json=self.project, headers={"If-Match": f'"{self.project["updated_at"]}"'})
        self.assertEqual(answer.status_code, 409)
        self.assertEqual(self.http.get(f"{self.base}/design").status_code, 404)

    def test_a_revision_holds_the_design_the_author_has_seen(self) -> None:
        seen = {"If-Match": f'"{self.project["updated_at"]}"'}
        newer = self.http.post("/api/projects", json={**self.project, "name": "Changed by a colleague"}).json()["project"]
        body = {"version_tag": "Rev.A"}
        self.assertEqual(self.http.post(f"{self.base}/revisions", json=body, headers=seen).status_code, 409)
        self.assertEqual(self.http.get(f"{self.base}/revisions").json(), [])
        current = {"If-Match": f'"{newer["updated_at"]}"'}
        self.assertEqual(self.http.post(f"{self.base}/revisions", json=body, headers=current).status_code, 201)

    def test_the_backup_brings_every_input_back(self) -> None:
        settings = {**self.project["settings"], "feeder_sq_mm2": 35, "declared_sccr_ka": 30}
        saved = self.http.post("/api/projects", json={**self.project, "settings": settings}).json()["project"]
        content = {**saved, "id": "PRJ-COPY", "name": "Copy"}
        copy = self.http.post("/api/projects", json=content).json()["project"]
        for key in ("settings", "loads", "layout_overrides", "client"):
            self.assertEqual(copy[key], saved[key], key)

    def test_invalid_values_are_refused(self) -> None:
        for change in ({"quantity": 0}, {"power_kw": -1}, {"phases": 2}, {"load_type": "laser"}, {"tag": ""}, {"power_kw": 1e9}):
            with self.subTest(change):
                body = {**self.project, "loads": [{**self.project["loads"][0], **change}]}
                self.assertEqual(self.http.post("/api/projects", json=body).status_code, 422)

    def test_a_project_never_grows_beyond_its_limit(self) -> None:
        unit = next(u for u in self.project["loads"] if u["load_type"] == "motor_inv")
        full = [{**unit, "id": f"u{i}", "tag": f"M{i}"} for i in range(MAX_LOADS)]
        self.assertEqual(self.http.post("/api/projects", json={**self.project, "loads": full}).status_code, 200)
        macro = self.http.get("/api/macros").json()[0]["macro_id"]
        self.assertEqual(self.http.post(f"{self.base}/macros/{macro}").status_code, 400)
        file = {"file": ("a.csv", b"Tag,Name,Type,kW\nX,Pump,motor,2.2\n")}
        self.assertEqual(self.http.post(f"{self.base}/import/loads", files=file, data={"mode": "append"}).status_code, 400)
        self.assertEqual(len(self.http.get(f"{self.base}/design").json()["project"]["loads"]), MAX_LOADS)
        self.assertEqual(self.http.post(f"{self.base}/import/loads", files=file, data={"mode": "replace"}).status_code, 200)
        text = "\n".join("Conveyor inverter 1.5 kW 1 unit" for _ in range(MAX_LOADS + 5))
        parsed = self.http.post("/api/copilot/parse", json={"prompt": text}).json()
        self.assertEqual(len(parsed["suggested_project"]["loads"]), MAX_LOADS)

    def test_schematics_can_be_left_out(self) -> None:
        full = self.http.get(f"{self.base}/design").json()
        light = self.http.get(f"{self.base}/design", headers={"X-Sheet-Svg": "omit"}).json()
        self.assertEqual({sheet["svg"] for sheet in light["schematic_sheets"]}, {""})
        self.assertTrue(all(sheet["svg"] for sheet in self.http.get(f"{self.base}/design").json()["schematic_sheets"]))
        self.assertEqual({**light, "schematic_sheets": []}, {**full, "schematic_sheets": []})

    def test_a_repeated_design_has_the_current_version(self) -> None:
        """The same content is not computed twice, but it must carry the time of the last change."""
        before = self.http.get(f"{self.base}/design").json()["project"]
        for _ in range(2):
            stamp = self.http.get(f"{self.base}/design").json()["project"]["updated_at"]
            saved = self.http.post("/api/projects", json=before, headers={"If-Match": f'"{stamp}"'})
            self.assertEqual(saved.status_code, 200)
            self.assertGreater(saved.json()["project"]["updated_at"], stamp)

    def test_every_export_format(self) -> None:
        from backend.exporters import EXPORT_FORMATS

        for fmt in EXPORT_FORMATS:
            with self.subTest(fmt):
                answer = self.http.get(f"{self.base}/export/{fmt}")
                self.assertEqual(answer.status_code, 200, answer.text[:200])
                self.assertGreater(len(answer.content), 200)
                self.assertIn("filename*=", answer.headers["content-disposition"])
        self.assertEqual(self.http.get(f"{self.base}/export/nothing").status_code, 400)
        self.assertEqual(self.http.get(f"{self.base}/export/svg", params={"sheet": 99}).status_code, 400)

    def test_korean_project_id(self) -> None:
        body = {**self.project, "id": "제어반-01"}
        self.assertEqual(self.http.post("/api/projects", json=body).status_code, 200)
        for fmt in ("bom_csv", "package_zip"):
            self.assertEqual(self.http.get(f"/api/projects/제어반-01/export/{fmt}").status_code, 200)

    def test_damaged_and_oversized_uploads(self) -> None:
        damaged = self.http.post(f"{self.base}/import/loads", files={"file": ("a.xlsx", b"PK\x03\x04 broken")})
        self.assertEqual(damaged.status_code, 400)
        big = io.BytesIO()
        with zipfile.ZipFile(big, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("xl/workbook.xml", b"0" * (110 * config.MIB))
        self.assertLess(len(big.getvalue()), config.MIB)
        self.assertEqual(self.http.post(f"{self.base}/import/loads", files={"file": ("a.xlsx", big.getvalue())}).status_code, 400)
        too_big = b"x" * (config.max_upload_bytes() + 2 * config.MIB)
        self.assertEqual(self.http.post(f"{self.base}/import/loads", files={"file": ("a.csv", too_big)}).status_code, 413)
        self.assertEqual(len(self.http.get("/api/projects").json()[0]["loads"]) > 0, True)

    def test_copilot_reports_text_without_loads(self) -> None:
        answer = self.http.post("/api/copilot/parse", json={"prompt": "hello there"})
        self.assertEqual(answer.status_code, 400)
        self.assertIn("No loads", answer.json()["detail"])

    def test_release_restore_and_delete(self) -> None:
        created = self.http.post(f"{self.base}/revisions", json={"version_tag": "Rev.A"})
        self.assertEqual(created.status_code, 201)
        self.assertEqual(self.http.post(f"{self.base}/revisions", json={"version_tag": "Rev.A"}).status_code, 409)
        rev = created.json()["id"]
        current = self.http.get(f"{self.base}/design").json()["project"]
        without_safety = [unit for unit in current["loads"] if unit["load_type"] != "safety_circuit"]
        self.http.post("/api/projects", json={**current, "loads": without_safety})
        unsafe = self.http.post(f"{self.base}/revisions", json={"version_tag": "Rev.B"}).json()
        self.assertGreater(unsafe["error_count"], 0)
        status = f"{self.base}/revisions/{unsafe['id']}/status"
        self.assertEqual(self.http.patch(status, json={"status": "Released"}).status_code, 409)
        self.assertEqual(self.http.patch(status, json={"status": "Released", "release_reason": "too short"}).status_code, 409)
        reason = {"status": "Released", "release_reason": "Emergency stop is part of the machine"}
        excepted = self.http.patch(status, json=reason).json()
        self.assertEqual(excepted["release_reason"], reason["release_reason"])
        self.assertTrue(excepted["released_by"] and excepted["released_at"])
        withdrawn = self.http.patch(status, json={"status": "Draft"}).json()
        self.assertEqual((withdrawn["release_reason"], withdrawn["released_by"], withdrawn["released_at"]), ("", "", ""))
        released = self.http.patch(f"{self.base}/revisions/{rev}/status", json={"status": "Released"}).json()
        self.assertEqual((released["status"], released["release_reason"]), ("Released", ""))
        diff = self.http.get(f"{self.base}/revisions/diff", params={"base_id": rev, "target_id": unsafe["id"]})
        self.assertEqual(diff.status_code, 200)
        restored = self.http.post(f"{self.base}/revisions/{rev}/restore").json()["project"]
        self.assertEqual(len(restored["loads"]), len(current["loads"]))
        self.assertEqual(self.http.delete(self.base).status_code, 200)
        self.assertEqual(self.http.get(f"{self.base}/design").status_code, 404)

    def test_a_revision_keeps_its_documents(self) -> None:
        photo = {"manufacturer": "", "part_number": ""}
        design = self.http.get(f"{self.base}/design").json()
        photo = {key: design["bom"][0][key] for key in photo}
        old, new = b"\xff\xd8\xffold", b"\xff\xd8\xffnew"
        self.http.post("/api/parts/photos", data=photo, files={"file": ("a.jpg", old)})
        reason = "Tested as a complete unit <b>"
        body = {"version_tag": "Rev A/1", "status": "Released", "release_reason": reason}
        without_safety = [unit for unit in design["project"]["loads"] if unit["load_type"] != "safety_circuit"]
        self.http.post("/api/projects", json={**design["project"], "loads": without_safety})
        revision = self.http.post(f"{self.base}/revisions", json=body).json()
        self.assertTrue(revision["has_documents"])

        def export(fmt: str, **params):
            return self.http.get(f"{self.base}/export/{fmt}", params={"revision_id": revision["id"], **params})

        before = {fmt: export(fmt).content for fmt in ("dossier_html", "bom_csv", "dxf", "layout_dxf", "svg", "plc_st", "plcopen_xml", "eplan_aml", "fat_md")}
        # Everything that the documents depend on changes afterwards.
        self.http.post("/api/projects", json={**design["project"], "loads": without_safety[:1], "name": "Another name"})
        self.http.post("/api/parts/photos", data=photo, files={"file": ("a.jpg", new)})
        for fmt, content in before.items():
            with self.subTest(fmt):
                answer = export(fmt)
                self.assertEqual(answer.content, content)
                self.assertIn(b"Tested as a complete unit", content)
                self.assertIn("Rev_A_1", answer.headers["content-disposition"])
        report = before["dossier_html"].decode()
        self.assertIn(base64.b64encode(old).decode(), report)
        self.assertNotIn("unit <b>", report)
        self.assertNotIn("Tested as", self.http.get(f"{self.base}/export/dossier_html").text)
        with zipfile.ZipFile(io.BytesIO(export("package_zip").content)) as archive:
            self.assertEqual(archive.read(next(n for n in archive.namelist() if n.endswith("Report.html"))), before["dossier_html"])
        self.assertEqual(len(self.http.get("/api/parts/photos").json()), 1)
        self.assertEqual(self.http.delete(self.base).status_code, 200)
        self.assertEqual(len(self.http.get("/api/parts/photos").json()), 1)

    def test_layout_move_rejects_unknown_components(self) -> None:
        good = {"positions": {"-F0": {"x_mm": 300, "y_mm": 200}}}
        self.assertEqual(self.http.post(f"{self.base}/layout/positions", json=good).status_code, 200)
        bad = {"positions": {"-NOPE": {"x_mm": 1, "y_mm": 1}}}
        self.assertEqual(self.http.post(f"{self.base}/layout/positions", json=bad).status_code, 400)
        design = self.http.post(f"{self.base}/layout/reset").json()
        self.assertEqual(design["project"]["layout_overrides"], {})

    def test_mcp_tools_validate_their_arguments(self) -> None:
        def call(name: str, **arguments):
            body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": arguments}}
            return self.http.post("/mcp", json=body).json()["result"]

        self.assertFalse(call("create_project_from_rfp", spec_text="2 pumps 5.5 kW, 1 e-stop")["isError"])
        self.assertFalse(call("generate_plc_interlock_st", project_id="PRJ-BAT01", requirement_text="비상정지 시 정지")["isError"])
        for arguments in (
            {"ambient_temp_c": 900}, {"plc_vendor": "Acme"}, {"unknown": 1}, {"ambient_temp_c": "hot"}, {},
        ):
            with self.subTest(arguments):
                self.assertTrue(call("switch_panel_vendor_or_standard", project_id="PRJ-BAT01", **arguments)["isError"])
        self.assertEqual(self.http.post("/mcp", json={"jsonrpc": "2.0", "method": "notifications/initialized"}).status_code, 202)
        self.assertEqual(self.http.post("/mcp", content=b"{").status_code, 400)


@unittest.skipIf(TEST_DATABASE_URL, "The old database is an SQLite file")
class TestVersionUpgradeTest(ApiTestCase):
    """Photos and release reasons of a test version of 0.10 stay usable."""

    def prepare_database(self, path: Path) -> None:
        with closing(sqlite3.connect(path)) as conn:
            conn.executescript(
                """
                CREATE TABLE part_photos (id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, part_key TEXT NOT NULL, manufacturer TEXT NOT NULL,
                    part_number TEXT NOT NULL, media_type TEXT NOT NULL, content BLOB NOT NULL, size_bytes INTEGER NOT NULL, uploaded_by TEXT NOT NULL,
                    created_at TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1, shows TEXT NOT NULL DEFAULT '', source_page TEXT NOT NULL DEFAULT '');
                CREATE INDEX part_photos_by_part ON part_photos (tenant_id, part_key);
                INSERT INTO part_photos VALUES ('OLD', 'TENANT-KBAT', 'pilz|x 1', 'Pilz', 'X 1', 'image/jpeg', x'FFD8FF01', 4, 'kim', '2026-12-01', 0, '', '');
                INSERT INTO part_photos VALUES ('NEW', 'TENANT-KBAT', 'pilz|x 1', 'Pilz', 'X 1', 'image/jpeg', x'FFD8FF02', 4, 'kim', '2026-12-02', 1, 'X 2', '');
                """
            )

    def test_photos_are_kept(self) -> None:
        client = self.local_client()
        (photo,) = client.get("/api/parts/photos").json()
        self.assertEqual((photo["id"], photo["part_number"], photo["shows"], photo["added_by"]), ("NEW", "X 1", "X 2", "kim"))
        self.assertEqual(client.get("/api/parts/photos/NEW").content, b"\xff\xd8\xff\x02")
        added = client.post("/api/parts/photos", data={"manufacturer": "pilz", "part_number": "x  1"}, files={"file": ("a.jpg", b"\xff\xd8\xffnew")})
        self.assertEqual(added.status_code, 201, added.text)
        self.assertEqual(len(client.get("/api/parts/photos").json()), 1)


@unittest.skipIf(TEST_DATABASE_URL, "The old database is an SQLite file")
class UpgradeTest(ApiTestCase):
    """The data of version 0.8.0 stays usable."""

    def prepare_database(self, path: Path) -> None:
        script = Path(__file__).with_name("fixtures") / "v0.8.0.sql"
        with closing(sqlite3.connect(path)) as conn:
            conn.executescript(script.read_text(encoding="utf-8"))

    def test_old_data_is_kept(self) -> None:
        client = self.local_client()
        (project,) = client.get("/api/projects").json()
        self.assertEqual((project["name"], len(project["loads"])), ("Edited in 0.8", 2))
        url = f"/api/projects/{project['id']}"

        design = client.get(f"{url}/design").json()
        placed = {c["tag"]: (c["x_mm"], c["y_mm"]) for c in design["panel_layout"]["components"]}
        self.assertEqual(placed["-Q0"], (200, 90))

        (revision,) = client.get(f"{url}/revisions").json()
        self.assertEqual(revision["version_tag"], "Rev.A")
        self.assertFalse(revision["has_documents"])
        self.assertEqual(client.get(f"{url}/export/bom_csv", params={"revision_id": revision["id"]}).status_code, 409)
        self.assertEqual(client.post(f"{url}/revisions/{revision['id']}/restore").status_code, 200)

        tenant = {"tenant_id": project["tenant_id"]}
        self.assertEqual(len(client.get("/api/catalog/custom", params=tenant).json()), 5)
        self.assertEqual([m["name"] for m in client.get("/api/macros/custom", params=tenant).json()], ["Own macro"])
        self.assertEqual(client.get("/api/llm/config", params=tenant).json()["model"], "llama3")


if __name__ == "__main__":
    unittest.main()
