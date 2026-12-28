"""End-to-end HTTP tests: a real server process in shared-server mode and in local workstation mode.

Set TEST_DATABASE_URL=postgresql://... to run the same tests on PostgreSQL (every server gets its own schema).
"""

from __future__ import annotations

import base64
import http.client
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
from pathlib import Path
from typing import Any, Optional

ROOT = Path(__file__).resolve().parent.parent
ADMIN = ("root@example.test", "Correct-Horse-42")


class Server:
    """uvicorn in its own process with its own database file."""

    def __init__(self, **env: str) -> None:
        self.dir = tempfile.TemporaryDirectory()
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        clean = {k: v for k, v in os.environ.items() if not k.startswith("PANELCRAFT_") and k != "DATABASE_URL"}
        self.env = {**clean, "PANELCRAFT_DB_PATH": str(Path(self.dir.name) / "api.db"), **env}
        if base := os.environ.get("TEST_DATABASE_URL"):
            import psycopg

            schema = f"t{uuid.uuid4().hex}"
            with psycopg.connect(base) as conn:
                conn.execute(f"CREATE SCHEMA {schema}")  # type: ignore[arg-type]
            self.env["DATABASE_URL"] = f"{base}?options=-csearch_path%3D{schema}"
        self.start()

    def start(self) -> None:
        self.log = open(Path(self.dir.name) / "server.log", "ab")
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "backend.main:app", "--host", "127.0.0.1", "--port", str(self.port), "--log-level", "warning"],
            cwd=ROOT, env=self.env, stdout=self.log, stderr=self.log,
        )
        for _ in range(200):
            if self.proc.poll() is not None:
                break
            try:
                if self.request("GET", "/api/health")[0] == 200:
                    return
            except OSError:
                time.sleep(0.05)
        output = self.output()
        self.stop()
        raise RuntimeError(f"server did not start: {output}")

    def output(self) -> str:
        return (Path(self.dir.name) / "server.log").read_text(errors="replace")

    def halt(self) -> None:
        self.proc.terminate()
        self.proc.wait(10)
        self.log.close()

    def stop(self) -> None:
        if self.proc.poll() is None:
            self.halt()
        self.dir.cleanup()

    def request(self, method: str, path: str, body: Any = None, token: str = "", headers: Optional[dict[str, str]] = None) -> tuple[int, Any]:
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        head = dict(headers or {})
        if token:
            head["Authorization"] = f"Bearer {token}"
        if body is not None and not isinstance(body, bytes):
            body = json.dumps(body).encode()
            head.setdefault("Content-Type", "application/json")
        conn.request(method, path, body=body, headers=head)
        res = conn.getresponse()
        raw = res.read()
        self.last_headers = {k.lower(): v for k, v in res.getheaders()}
        conn.close()
        try:
            return res.status, json.loads(raw)
        except ValueError:
            return res.status, raw

    def upload(self, path: str, filename: str, data: bytes, token: str = "", **fields: str) -> tuple[int, Any]:
        boundary = uuid.uuid4().hex
        parts = [f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k, v in fields.items()]
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"\r\n\r\n'.encode() + data + b"\r\n")
        body = b"".join(parts) + f"--{boundary}--\r\n".encode()
        return self.request("POST", path, body, token, {"Content-Type": f"multipart/form-data; boundary={boundary}"})

    def login(self, email: str, password: str) -> str:
        status, data = self.request("POST", "/api/auth/login", {"email": email, "password": password})
        assert status == 200, (status, data)
        return data["access_token"]


def project(pid: str, tenant: str, **over: Any) -> dict[str, Any]:
    load = {"id": "l1", "tag": "PUMP_01", "name": "급수 펌프", "load_type": "motor_dol", "power_kw": 2.2, "quantity": 1, "voltage": 380, "phases": 3}
    safety = {"id": "l2", "tag": "SAFETY_01", "name": "비상정지", "load_type": "safety_circuit", "quantity": 1, "voltage": 24, "phases": 0, "safety_level": "PLd"}
    return {"id": pid, "tenant_id": tenant, "name": "현장 A 제어반", "loads": [load, safety], **over}


class SharedServerTest(unittest.TestCase):
    """PANELCRAFT_AUTH_REQUIRED=true: two organizations that must never see each other."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.srv = Server(
            PANELCRAFT_AUTH_REQUIRED="true",
            PANELCRAFT_JWT_SECRET="t" * 20 + uuid.uuid4().hex,
            PANELCRAFT_ADMIN_EMAIL=ADMIN[0],
            PANELCRAFT_ADMIN_PASSWORD=ADMIN[1],
            PANELCRAFT_ORG_NAME="Org A",
            HTTPS_PROXY="http://127.0.0.1:9",  # no internet
            https_proxy="http://127.0.0.1:9",
        )
        cls.addClassCleanup(cls.srv.stop)
        req = cls.srv.request
        cls.root = cls.srv.login(*ADMIN)
        cls.org_a = req("GET", "/api/tenants", token=cls.root)[1][0]["id"]
        cls.org_b = "ORG-B"
        assert req("POST", "/api/tenants", {"id": cls.org_b, "name": "Org B"}, cls.root)[0] == 200
        cls.tokens = {}
        for org, name in ((cls.org_a, "a"), (cls.org_b, "b")):
            for role in ("admin", "reviewer", "designer", "viewer"):
                email = f"{role}@{name}.test"
                body = {"email": email, "password": "Pass-word-1234", "full_name": f"{role} {name}", "role": role, "tenant_id": org}
                status, data = req("POST", "/api/auth/users", body, cls.root)
                assert status == 200, data
                cls.tokens[role, name] = cls.srv.login(email, "Pass-word-1234")
        status, data = req("POST", "/api/projects", project("PRJ-A1", cls.org_a), cls.tokens["designer", "a"])
        assert status == 200, data

    def call(self, method: str, path: str, body: Any = None, who: tuple[str, str] = ("designer", "a")) -> tuple[int, Any]:
        return self.srv.request(method, path, body, self.tokens[who])

    def test_everything_needs_a_login(self) -> None:
        from backend.main import app

        public = {"/", "/sw.js", "/manifest.json", "/api/health", "/api/auth/login", "/api/auth/me", "/api/auth/register", "/api/templates/{kind}"}
        checked = 0
        for route in app.routes:
            path = getattr(route, "path", "")
            if path in public or not path.startswith(("/api", "/mcp")):
                continue
            for method in route.methods - {"HEAD", "OPTIONS"}:  # type: ignore[attr-defined]
                concrete = path.replace("{project_id}", "PRJ-A1").replace("{fmt}", "bom_csv").replace("{", "").replace("}", "")
                status, _ = self.srv.request(method, concrete, {} if method != "GET" else None)
                self.assertEqual(status, 401, f"{method} {path}")
                checked += 1
        self.assertGreater(checked, 35)
        self.assertEqual(self.srv.request("POST", "/api/auth/register", {"email": "x@y.test", "password": "Pass-word-1234", "full_name": "x"})[0], 403)

    def test_no_demo_data_or_demo_accounts(self) -> None:
        self.assertEqual(self.srv.request("POST", "/api/auth/login", {"email": "admin@panelcraft.ai", "password": "admin1234"})[0], 401)
        ids = {p["id"] for p in self.srv.request("GET", "/api/projects", token=self.root)[1]}
        self.assertNotIn("PRJ-BAT01", ids)

    def test_other_organization_sees_nothing(self) -> None:
        b = ("admin", "b")
        self.assertNotIn("PRJ-A1", {p["id"] for p in self.call("GET", "/api/projects", who=b)[1]})
        self.assertEqual(self.call("GET", f"/api/projects?tenant_id={self.org_a}", who=b)[0], 403)
        self.assertEqual({t["id"] for t in self.call("GET", "/api/tenants", who=b)[1]}, {self.org_b})
        rev = self.call("POST", "/api/projects/PRJ-A1/revisions", {"version_tag": f"iso-{uuid.uuid4().hex[:6]}"})[1]
        for method, path, body in (
            ("GET", "/api/projects/PRJ-A1/design", None),
            ("GET", "/api/projects/PRJ-A1/export/package_zip", None),
            ("GET", f"/api/projects/PRJ-A1/export/bom_csv?revision_id={rev['id']}", None),
            ("GET", "/api/projects/PRJ-A1/revisions", None),
            ("DELETE", "/api/projects/PRJ-A1", None),
            ("POST", "/api/projects/PRJ-A1/layout/reset", None),
            ("POST", f"/api/projects/PRJ-A1/revisions/{rev['id']}/restore", None),
            ("POST", "/api/projects/PRJ-A1/copilot/interlock", {"requirement_text": "비상정지"}),
        ):
            self.assertEqual(self.call(method, path, body, b)[0], 404, path)
        # Saving over a foreign id must neither overwrite nor move the project
        self.assertEqual(self.call("POST", "/api/projects", project("PRJ-A1", self.org_b, name="탈취"), b)[0], 409)
        self.assertEqual(self.call("GET", "/api/projects/PRJ-A1/design")[1]["project"]["name"], "현장 A 제어반")
        self.assertEqual(self.call("POST", "/api/projects", project("PRJ-X", self.org_a), b)[0], 403)
        for who, count in ((b, 0), (("viewer", "a"), 1)):
            entries = self.call("GET", "/api/audit?limit=500", who=who)[1]
            self.assertEqual(any(e["project_id"] == "PRJ-A1" for e in entries), bool(count))
        users = self.call("GET", "/api/auth/users", who=b)[1]
        self.assertTrue(users and all(u["tenant_id"] == self.org_b for u in users))
        self.assertNotIn("password_hash", users[0])

    def test_revision_of_another_project_is_not_reachable(self) -> None:
        self.assertEqual(self.call("POST", "/api/projects", project("PRJ-B9", self.org_b), ("designer", "b"))[0], 200)
        rev = self.call("POST", "/api/projects/PRJ-A1/revisions", {"version_tag": f"x-{uuid.uuid4().hex[:6]}"})[1]
        b = ("reviewer", "b")
        self.assertEqual(self.call("GET", f"/api/projects/PRJ-B9/export/bom_csv?revision_id={rev['id']}", who=b)[0], 404)
        self.assertEqual(self.call("GET", f"/api/projects/PRJ-B9/revisions/diff?base_id={rev['id']}&target_id={rev['id']}", who=b)[0], 404)
        self.assertEqual(self.call("PATCH", f"/api/projects/PRJ-B9/revisions/{rev['id']}/status", {"status": "Released"}, b)[0], 404)

    def test_mcp_follows_organization_and_role(self) -> None:
        def tool(name: str, args: dict[str, Any], who: tuple[str, str]) -> dict[str, Any]:
            rpc = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}}
            return self.call("POST", "/mcp", rpc, who)[1]["result"]

        self.assertTrue(tool("get_panel_design_summary", {"project_id": "PRJ-A1"}, ("admin", "b"))["isError"])
        self.assertFalse(tool("get_panel_design_summary", {"project_id": "PRJ-A1"}, ("viewer", "a"))["isError"])
        self.assertEqual(len(tool("list_tenants", {}, ("admin", "b"))["structuredContent"]["tenants"]), 1)
        self.assertIn("403", tool("add_load_unit", {"project_id": "PRJ-A1", "tag": "X", "name": "x", "load_type": "heater", "power_kw": 1}, ("viewer", "a"))["content"][0]["text"])
        read = {"jsonrpc": "2.0", "id": 1, "method": "resources/read", "params": {"uri": "panelcraft://projects/PRJ-A1/main.st"}}
        self.assertIn("error", self.call("POST", "/mcp", read, ("admin", "b"))[1])
        self.assertIn("result", self.call("POST", "/mcp", read, ("viewer", "a"))[1])

    def test_roles(self) -> None:
        v = ("viewer", "a")
        self.assertEqual(self.call("POST", "/api/projects", project("PRJ-A1", self.org_a), v)[0], 403)
        self.assertEqual(self.call("DELETE", "/api/projects/PRJ-A1", who=v)[0], 403)
        self.assertEqual(self.call("GET", "/api/auth/users", who=("designer", "a"))[0], 403)
        # An organization admin manages its own accounts only
        body = {"email": "new@b.test", "password": "Pass-word-1234", "full_name": "n", "role": "viewer", "tenant_id": self.org_b}
        self.assertEqual(self.call("POST", "/api/auth/users", body, ("admin", "a"))[0], 403)
        self.assertEqual(self.call("POST", "/api/tenants", {"id": "ORG-C", "name": "C"}, ("admin", "a"))[0], 403)
        for path in ("/api/llm/config", "/api/llm/test"):
            cfg = {"provider": "openai_compat", "base_url": "http://127.0.0.1:9/v1", "model": "m"}
            self.assertEqual(self.call("POST", path, cfg, ("admin", "a"))[0], 403)
        self.assertEqual(self.call("POST", "/api/update/config", {"github_repo": "a/b"}, ("admin", "a"))[0], 403)

    def test_organization_admin_cannot_take_over_the_platform_account(self) -> None:
        root = next(u for u in self.srv.request("GET", "/api/auth/users", token=self.root)[1] if u["email"] == ADMIN[0])
        for change in ({"new_password": "Taken-over-1234"}, {"role": "viewer"}, {"full_name": "x"}):
            self.assertEqual(self.call("PATCH", f"/api/auth/users/{root['id']}", change, ("admin", "a"))[0], 403)
        self.assertEqual(self.call("DELETE", f"/api/auth/users/{root['id']}", who=("admin", "a"))[0], 403)
        self.srv.login(*ADMIN)
        # The address is reserved as well while nobody has it
        srv = Server(PANELCRAFT_AUTH_REQUIRED="true", PANELCRAFT_JWT_SECRET="u" * 40, PANELCRAFT_ADMIN_EMAIL="boss@c.test", PANELCRAFT_ADMIN_PASSWORD=ADMIN[1], PANELCRAFT_PLATFORM_ADMINS="Operator@c.test")
        self.addCleanup(srv.stop)
        boss = srv.login("boss@c.test", ADMIN[1])
        org = srv.request("GET", "/api/tenants", token=boss)[1][0]["id"]
        body = {"email": " operator@C.test", "password": "Pass-word-1234", "full_name": "o", "role": "admin", "tenant_id": org}
        self.assertEqual(srv.request("POST", "/api/auth/users", body, boss)[0], 403)
        self.assertEqual(srv.request("POST", "/api/auth/users", {**body, "email": "other@c.test"}, boss)[0], 200)

    def test_llm_key_is_never_returned_or_sent_elsewhere(self) -> None:
        cfg = {"provider": "openai_compat", "base_url": "http://127.0.0.1:9/v1", "model": "m", "api_key": "sk-secret-value"}
        status, saved = self.srv.request("POST", "/api/llm/config", cfg, self.root)
        self.assertEqual((status, saved["api_key"], saved["api_key_set"]), (200, "", True))
        self.assertNotIn("sk-secret-value", json.dumps(self.call("GET", "/api/llm/config")[1]))
        keep = self.srv.request("POST", "/api/llm/config", {**cfg, "api_key": "", "model": "m2"}, self.root)[1]
        self.assertTrue(keep["api_key_set"])
        moved = self.srv.request("POST", "/api/llm/config", {**cfg, "api_key": "", "base_url": "http://127.0.0.1:10/v1"}, self.root)[1]
        self.assertFalse(moved["api_key_set"])
        self.assertEqual(self.srv.request("POST", "/api/llm/config", {**cfg, "base_url": "file:///etc/passwd"}, self.root)[0], 422)
        self.assertEqual(self.srv.request("POST", "/api/llm/config", {"provider": "builtin"}, self.root)[0], 200)

    def test_password_change_and_account_removal_end_sessions(self) -> None:
        body = {"email": "temp@a.test", "password": "Pass-word-1234", "full_name": "t", "role": "designer", "tenant_id": self.org_a}
        uid = self.srv.request("POST", "/api/auth/users", body, self.root)[1]["id"]
        self.assertEqual(self.srv.request("POST", "/api/auth/users", body, self.root)[0], 409)
        self.assertEqual(self.srv.request("POST", "/api/auth/users", {**body, "email": "w@a.test", "password": "short"}, self.root)[0], 422)
        old = self.srv.login("temp@a.test", "Pass-word-1234")
        change = {"current_password": "wrong", "new_password": "Another-pass-99"}
        self.assertEqual(self.srv.request("POST", "/api/auth/password", change, old)[0], 403)
        status, data = self.srv.request("POST", "/api/auth/password", {**change, "current_password": "Pass-word-1234"}, old)
        self.assertEqual(status, 200)
        self.assertEqual(self.srv.request("GET", "/api/projects", token=old)[0], 401)
        new = data["access_token"]
        self.assertEqual(self.srv.request("GET", "/api/projects", token=new)[0], 200)
        # A role change applies to tokens that are already out
        self.assertEqual(self.srv.request("PATCH", f"/api/auth/users/{uid}", {"role": "viewer"}, self.root)[0], 200)
        self.assertEqual(self.srv.request("POST", "/api/projects", project("PRJ-T1", self.org_a), new)[0], 403)
        self.assertEqual(self.srv.request("DELETE", f"/api/auth/users/{uid}", token=self.root)[0], 200)
        self.assertEqual(self.srv.request("GET", "/api/projects", token=new)[0], 401)

    def test_login_is_throttled(self) -> None:
        codes = [self.srv.request("POST", "/api/auth/login", {"email": "nobody@a.test", "password": "x"})[0] for _ in range(12)]
        self.assertEqual(codes[0], 401)
        self.assertEqual(codes[-1], 429)
        self.srv.login("viewer@a.test", "Pass-word-1234")  # other accounts still work

    def test_concurrent_edit_is_reported_not_overwritten(self) -> None:
        first = self.call("POST", "/api/projects", project("PRJ-A2", self.org_a))[1]["project"]
        other = self.call("POST", "/api/projects", {**first, "name": "동료가 수정"})[1]["project"]
        self.assertNotEqual(first["updated_at"], other["updated_at"])
        status, body = self.call("POST", "/api/projects", {**first, "name": "오래된 화면에서 저장"})
        self.assertEqual(status, 409, body)
        self.assertEqual(self.call("GET", "/api/projects/PRJ-A2/design")[1]["project"]["name"], "동료가 수정")

    def test_saving_does_not_bring_a_deleted_project_back(self) -> None:
        loaded = self.call("POST", "/api/projects", project("PRJ-D1", self.org_a))[1]["project"]
        self.assertEqual(self.call("DELETE", "/api/projects/PRJ-D1")[0], 200)
        self.assertEqual(self.call("POST", "/api/projects", loaded)[0], 410)
        self.assertEqual(self.call("GET", "/api/projects/PRJ-D1/design")[0], 404)
        self.assertEqual(self.call("POST", "/api/projects?create=true", loaded)[0], 200)

    def test_revision_holds_the_design_the_user_has_seen(self) -> None:
        seen = self.call("POST", "/api/projects", project("PRJ-R1", self.org_a))[1]["project"]
        newer = self.call("POST", "/api/projects", {**seen, "name": "동료가 수정"})[1]["project"]
        body = {"version_tag": "Rev.A", "summary": "확인함"}
        self.assertEqual(self.call("POST", "/api/projects/PRJ-R1/revisions", {**body, "updated_at": seen["updated_at"]})[0], 409)
        self.assertEqual(self.call("GET", "/api/projects/PRJ-R1/revisions")[1], [])
        self.assertEqual(self.call("POST", "/api/projects/PRJ-R1/revisions", {**body, "updated_at": newer["updated_at"]})[0], 200)

    def test_specification_keeps_the_conditions_entered_before(self) -> None:
        entered = {"power_system": "3P_480V_60Hz", "standard_profile": "UL 508A", "preferred_vendor": "ABB", "plc_vendor": "Rockwell Automation", "ambient_temp_c": 50, "feeder_sq_mm2": 35}
        self.call("POST", "/api/projects", project("PRJ-S1", self.org_a, loads=[], settings=entered))

        def read(text: str, **over: Any) -> dict[str, Any]:
            status, data = self.call("POST", "/api/copilot/parse", {"prompt": text, "tenant_id": self.org_a, "project_id": "PRJ-S1", **over})
            self.assertEqual(status, 200, data)
            return data["suggested_project"]

        draft = read("펌프 5.5kW 2대, 비상정지 1개소")
        self.assertEqual({k: draft["settings"][k] for k in entered}, entered)
        self.assertEqual(draft["loads"][0]["voltage"], 480)
        stated = read("주전원 3상 380V, 주위온도 40도, 지멘스 PLC, 펌프 5.5kW 2대")
        self.assertEqual({k: stated["settings"][k] for k in entered}, {**entered, "power_system": "3P_380V_60Hz", "ambient_temp_c": 40, "plc_vendor": "Siemens"})
        self.assertEqual(self.call("POST", "/api/copilot/parse", {"prompt": "펌프 5.5kW", "tenant_id": self.org_b, "project_id": "PRJ-S1"}, ("designer", "b"))[0], 404)
        status, data = self.srv.upload("/api/copilot/parse-pdf", "spec.txt", "펌프 5.5kW 2대".encode(), self.tokens["designer", "a"], tenant_id=self.org_a, project_id="PRJ-S1")
        self.assertEqual((status, data["suggested_project"]["settings"]["preferred_vendor"]), (200, "ABB"), data)

    def test_new_project_never_overwrites_one(self) -> None:
        first = project("PRJ-N1", self.org_a)
        self.assertEqual(self.call("POST", "/api/projects?create=true", first)[0], 200)
        for who, org in ((("designer", "a"), self.org_a), (("designer", "b"), self.org_b)):
            status, body = self.call("POST", "/api/projects?create=true", project("PRJ-N1", org, name="덮어쓰기"), who)
            self.assertEqual((status, "이미 사용 중" in body["detail"]), (409, True))
        self.assertEqual(self.call("GET", "/api/projects/PRJ-N1/design")[1]["project"]["name"], "현장 A 제어반")

    def test_save_to_a_file_and_open_it(self) -> None:
        self.call("POST", "/api/projects", project("PRJ-F1", self.org_a, name="파일 시험", layout_overrides={"-Q0": {"x_mm": 90, "y_mm": 70}}))
        status, content = self.call("GET", "/api/projects/PRJ-F1/export/project")
        self.assertEqual(status, 200)
        self.assertIn('filename="PRJ-F1.panelcraft.json"', self.srv.last_headers["content-disposition"])
        data = json.dumps(content).encode()

        def open_file(raw: bytes = data, who: tuple[str, str] = ("designer", "a"), org: str = "", **fields: str) -> tuple[int, Any]:
            return self.srv.upload("/api/projects/open", "x.panelcraft.json", raw, self.tokens[who], tenant_id=org or self.org_a, **fields)

        # The number is taken: opened beside the original, which stays as it is
        status, copy = open_file()
        self.assertEqual((status, copy["design"]["project"]["id"]), (200, "PRJ-F1-2"), copy)
        self.assertIn("PRJ-F1-2", copy["warnings"][0])
        self.assertEqual(copy["design"]["project"]["layout_overrides"], {"-Q0": {"x_mm": 90, "y_mm": 70}})
        # In place of the changed original
        self.call("POST", "/api/projects", project("PRJ-F1", self.org_a, name="바뀐 이름", loads=[]))
        status, body = open_file(mode="replace")
        self.assertEqual((status, body["warnings"]), (200, []))
        back = self.call("GET", "/api/projects/PRJ-F1/design")[1]["project"]
        self.assertEqual((back["name"], len(back["loads"])), ("파일 시험", 2))
        # Another organization gets a project of its own and cannot reach this one with the file
        b = ("designer", "b")
        self.assertEqual(open_file(who=b, org=self.org_b, mode="replace")[0], 404)
        status, body = open_file(who=b, org=self.org_b)
        self.assertEqual((status, body["design"]["project"]["tenant_id"]), (200, self.org_b))
        self.assertEqual(open_file(who=b)[0], 403)
        # An organization or a version written into the file has no effect
        forged = json.dumps({**content, "project": {**content["project"], "id": "PRJ-F9", "tenant_id": self.org_b, "updated_at": "2001-01-01"}}).encode()
        opened = open_file(forged)[1]["design"]["project"]
        self.assertEqual((opened["id"], opened["tenant_id"], opened["updated_at"][:4] > "2001"), ("PRJ-F9", self.org_a, True))
        # Refused: no permission to edit, not a project file, a number that is no file name, too much
        self.assertEqual(open_file(who=("viewer", "a"))[0], 403)
        self.assertEqual(open_file(b"tag,name\n")[0], 422)
        for change in ({"id": "../../etc"}, {"loads": content["project"]["loads"] * 5000}):
            self.assertEqual(open_file(json.dumps({**content, "project": {**content["project"], **change}}).encode())[0], 422)
        self.assertEqual(open_file(mode="other")[0], 422)

    def test_release_workflow(self) -> None:
        reviewer = ("reviewer", "a")
        self.call("POST", "/api/projects", project("PRJ-A3", self.org_a))
        base = "/api/projects/PRJ-A3/revisions"
        self.assertEqual(self.call("POST", base, {"version_tag": "R0", "status": "Released"})[0], 403)  # designer
        self.assertEqual(self.call("POST", base, {"version_tag": "R0", "status": "Whatever"}, reviewer)[0], 422)
        rev = self.call("POST", base, {"version_tag": "R1", "author": "사칭한 이름"})[1]
        self.assertEqual(rev["author"], "designer a (designer)")
        self.assertEqual(rev["error_count"], 0, self.call("GET", "/api/projects/PRJ-A3/design")[1]["rule_checks"])
        self.assertEqual(self.call("POST", base, {"version_tag": "R1"})[0], 409)
        released = self.call("PATCH", f"{base}/{rev['id']}/status", {"status": "Released"}, reviewer)[1]
        self.assertEqual((released["status"], released["released_by"]), ("Released", "reviewer a (reviewer)"))
        self.assertEqual(self.call("PATCH", f"{base}/{rev['id']}/status", {"status": "Draft"}, reviewer)[0], 409)
        self.assertEqual(self.call("DELETE", "/api/projects/PRJ-A3", who=("admin", "a"))[0], 409)

        # The released documents stay as they were although the working copy moves on
        before = self.call("GET", f"/api/projects/PRJ-A3/export/bom_csv?revision_id={rev['id']}")[1].decode("utf-8-sig")
        self.assertIn("R1 · Released · 승인 reviewer a", before)
        changed = project("PRJ-A3", self.org_a)
        changed["loads"][0]["power_kw"] = 0
        self.assertEqual(self.call("POST", "/api/projects", changed)[0], 200)
        self.assertEqual(self.call("GET", f"/api/projects/PRJ-A3/export/bom_csv?revision_id={rev['id']}")[1].decode("utf-8-sig"), before)
        self.assertIn("작업본 (미발행)", self.call("GET", "/api/projects/PRJ-A3/export/bom_csv")[1].decode("utf-8-sig"))

        # Open ERRORs need a written reason, which ends up on the documents and in the audit log
        bad = self.call("POST", base, {"version_tag": "R2"})[1]
        self.assertGreater(bad["error_count"], 0)
        self.assertEqual(self.call("PATCH", f"{base}/{bad['id']}/status", {"status": "Released"}, reviewer)[0], 409)
        self.assertEqual(self.call("POST", base, {"version_tag": "R3", "status": "Released"}, reviewer)[0], 409)
        reason = "발주처 승인 하에 용량은 현장에서 확정 예정"
        ok = self.call("PATCH", f"{base}/{bad['id']}/status", {"status": "Released", "waiver_reason": reason}, reviewer)[1]
        self.assertEqual(ok["waiver_reason"], reason)
        self.assertIn(reason, self.call("GET", f"/api/projects/PRJ-A3/export/fat_md?revision_id={bad['id']}")[1].decode())
        self.assertTrue(any(reason in e["detail"] for e in self.call("GET", "/api/audit?limit=500")[1]))

    def test_every_export_of_a_revision(self) -> None:
        rev = self.call("POST", "/api/projects/PRJ-A1/revisions", {"version_tag": f"발행 {uuid.uuid4().hex[:4]}"})[1]
        for fmt in ("package_zip", "dossier_html", "eplan_aml", "eplan_ema", "eplan_parts_csv", "plcopen_xml", "dxf", "layout_dxf", "bom_csv",
                    "io_csv", "terminals_csv", "wire_labels_csv", "plc_st", "fat_md", "svg", "layout_svg"):
            for query in ("", f"?revision_id={rev['id']}"):
                status, data = self.call("GET", f"/api/projects/PRJ-A1/export/{fmt}{query}")
                self.assertEqual(status, 200, (fmt, data))
                self.assertTrue(self.srv.last_headers["content-disposition"].startswith("attachment"))
        self.assertEqual(self.call("GET", "/api/projects/PRJ-A1/export/nope")[0], 400)

    def test_catalog_import_is_per_organization(self) -> None:
        csv = "분류,제조사,파트넘버,정격값,규격,단가,납기,Icu(kA)\n차단기,LS Electric,ORG-A-ONLY,30,사내,1000,1,50\n".encode("utf-8")
        status, data = self.srv.upload("/api/import/catalog", "cat.csv", csv, self.tokens["admin", "a"], tenant_id=self.org_a)
        self.assertEqual((status, data["imported_count"]), (200, 1), data)
        item = data["items"][0]
        self.assertEqual(item["icu_ka"], 50)
        self.assertEqual(self.srv.upload("/api/import/catalog", "cat.csv", csv, self.tokens["admin", "a"], tenant_id=self.org_b)[0], 403)
        self.assertEqual(self.call("GET", "/api/catalog/custom", who=("admin", "b"))[1], [])
        self.assertEqual(self.call("DELETE", f"/api/catalog/custom/{item['id']}", who=("admin", "b"))[0], 404)
        self.assertEqual(self.call("DELETE", f"/api/catalog/custom/{item['id']}", who=("admin", "a"))[0], 200)

    def test_part_photos(self) -> None:
        self.call("POST", "/api/projects", project("PRJ-A4", self.org_a))
        design = "/api/projects/PRJ-A4/design"
        report = "/api/projects/PRJ-A4/export/dossier_html"
        part = next(b for b in self.call("GET", design)[1]["bom"] if b["source"] == "reference")
        self.assertEqual(part["photo_id"], "")
        jpg, png = b"\xff\xd8\xff\xe0first" + b"\x00\xff" * 50, b"\x89PNG\r\n\x1a\nsecond"

        def send(data: bytes, who: tuple[str, str] = ("designer", "a"), **over: str) -> tuple[int, Any]:
            fields = {"tenant_id": self.org_a, "manufacturer": part["manufacturer"], "part_number": part["part_number"], **over}
            return self.srv.upload("/api/parts/photos", "photo.jpg", data, self.tokens[who], **fields)

        def current() -> str:
            return next(b for b in self.call("GET", design)[1]["bom"] if b["part_number"] == part["part_number"])["photo_id"]

        self.assertEqual(send(jpg, ("viewer", "a"))[0], 403)
        self.assertEqual(send(jpg, ("admin", "b"))[0], 403)
        self.assertEqual(send(b"<svg xmlns='http://www.w3.org/2000/svg'><script/></svg>")[0], 415)
        self.assertEqual(send(b"\xff\xd8\xff" + b"0" * (2 * 1024 * 1024))[0], 413)
        self.assertEqual(send(jpg, part_number="미선정 (차단기 ≥500A)")[0], 422)
        self.assertEqual(current(), "")

        # Shown for the part however its name is spaced, to every role of this organization only
        status, first = send(jpg, part_number=f"  {part['part_number'].lower()} ")
        self.assertEqual(status, 200, first)
        self.assertEqual(current(), first["id"])
        url = f"/api/parts/photos/{first['id']}"
        self.assertEqual(self.call("GET", url, who=("viewer", "a")), (200, jpg))
        self.assertEqual(self.srv.last_headers["content-type"], "image/jpeg")
        self.assertEqual(self.srv.request("GET", url)[0], 401)
        self.assertEqual(self.call("GET", url, who=("admin", "b"))[0], 404)
        self.assertEqual(self.call("DELETE", url, who=("admin", "b"))[0], 404)
        self.assertEqual(self.call("DELETE", url, who=("viewer", "a"))[0], 403)
        self.assertIn(base64.b64encode(jpg), self.call("GET", report)[1])

        # An archived revision keeps its photo after the photo was replaced and deleted
        rev = self.call("POST", "/api/projects/PRJ-A4/revisions", {"version_tag": "R1"})[1]
        second = send(png)[1]
        self.assertEqual(current(), second["id"])
        third = send(jpg)[1]
        self.assertEqual(self.call("GET", f"/api/parts/photos/{second['id']}")[0], 404)  # never archived, so really gone
        self.assertEqual(self.call("DELETE", f"/api/parts/photos/{third['id']}")[0], 200)
        self.assertEqual(current(), "")
        self.assertNotIn(b"data:image", self.call("GET", report)[1])
        self.assertIn(base64.b64encode(jpg), self.call("GET", f"{report}?revision_id={rev['id']}")[1])

    def test_maker_photos_without_internet(self) -> None:
        def fetch(parts: list[tuple[str, str]], who: tuple[str, str] = ("designer", "a")) -> tuple[int, Any]:
            named = [{"manufacturer": m, "part_number": p} for m, p in parts]
            return self.call("POST", "/api/parts/photos/makers", {"tenant_id": self.org_a, "parts": named}, who=who)

        own = {"tenant_id": self.org_a, "manufacturer": "LS Electric", "part_number": "XGP-ACF2"}
        jpg = b"\xff\xd8\xff\xe0own"
        photo = self.srv.upload("/api/parts/photos", "photo.jpg", jpg, self.tokens["designer", "a"], **own)[1]
        self.assertEqual(fetch([("LS Electric", "XGI-CPUUN")], ("viewer", "a"))[0], 403)
        self.assertEqual(fetch([("LS Electric", "XGI-CPUUN")], ("admin", "b"))[0], 403)
        status, result = fetch([("LS Electric", "xgp-acf2"), ("LS Electric", "XGI-CPUUN"), ("Nobody", "X-1")])
        self.assertEqual(status, 200, result)
        self.assertEqual(result["saved"], [])
        self.assertEqual([p["part_number"] for p in result["failed"]], ["XGI-CPUUN"])
        self.assertEqual([p["part_number"] for p in result["unknown"]], ["X-1"])
        self.assertEqual(self.call("GET", f"/api/parts/photos/{photo['id']}"), (200, jpg))

    def test_bad_input_is_refused(self) -> None:
        for pid in ("../etc", "a b", 'x"y', ""):
            self.assertEqual(self.call("POST", "/api/projects", project(pid, self.org_a))[0], 422, pid)
        huge = project("PRJ-H", self.org_a)
        huge["loads"][0]["quantity"] = 1000
        huge["loads"] = [{**huge["loads"][0], "id": f"l{i}", "tag": f"P{i}"} for i in range(6)]
        self.assertEqual(self.call("POST", "/api/projects", huge)[0], 422)
        t = self.tokens["designer", "a"]
        path = "/api/projects/PRJ-A1/import/loads"
        for name, data in (("x.xlsx", b"PK\x03\x04broken"), ("x.xlsx", b"not a zip"), ("x.xls", b"\xd0\xcf\x11\xe0" + b"0" * 64), ("x.csv", b"hello")):
            self.assertEqual(self.srv.upload(path, name, data, t)[0], 400, name)
        self.assertEqual(self.srv.upload(path, "big.csv", b"a" * (22 * 1024 * 1024), t)[0], 413)
        self.assertEqual(self.call("POST", "/api/copilot/parse", {"prompt": "안녕하세요", "tenant_id": self.org_a})[0], 422)

    def test_security_headers(self) -> None:
        self.srv.request("GET", "/")
        self.assertIn("script-src 'self'", self.srv.last_headers["content-security-policy"])
        self.assertEqual(self.srv.last_headers["x-frame-options"], "DENY")
        self.srv.request("GET", "/api/health", headers={"Origin": "https://evil.test"})
        self.assertNotIn("access-control-allow-origin", self.srv.last_headers)


class ProductionStartTest(unittest.TestCase):
    def assert_refuses(self, text: str, **env: str) -> None:
        with self.assertRaises(RuntimeError) as ctx:
            Server(PANELCRAFT_AUTH_REQUIRED="true", **env).stop()
        self.assertIn(text, str(ctx.exception))

    def test_refuses_unsafe_configuration(self) -> None:
        good = "s" * 40
        self.assert_refuses("PANELCRAFT_JWT_SECRET", PANELCRAFT_ADMIN_EMAIL=ADMIN[0], PANELCRAFT_ADMIN_PASSWORD=ADMIN[1])
        self.assert_refuses("PANELCRAFT_JWT_SECRET", PANELCRAFT_JWT_SECRET="short", PANELCRAFT_ADMIN_EMAIL=ADMIN[0], PANELCRAFT_ADMIN_PASSWORD=ADMIN[1])
        self.assert_refuses("PANELCRAFT_ADMIN_EMAIL", PANELCRAFT_JWT_SECRET=good)
        self.assert_refuses("", PANELCRAFT_JWT_SECRET=good, PANELCRAFT_ADMIN_EMAIL=ADMIN[0], PANELCRAFT_ADMIN_PASSWORD="admin1234")

    def test_demo_database_moved_to_a_shared_server_is_locked(self) -> None:
        srv = Server()
        self.addCleanup(srv.stop)
        self.assertEqual(srv.request("POST", "/api/auth/login", {"email": "admin@panelcraft.ai", "password": "admin1234"})[0], 200)
        srv.halt()
        srv.env.update(PANELCRAFT_AUTH_REQUIRED="true", PANELCRAFT_JWT_SECRET="s" * 40, PANELCRAFT_ADMIN_EMAIL=ADMIN[0], PANELCRAFT_ADMIN_PASSWORD=ADMIN[1])
        srv.start()
        self.assertEqual(srv.request("POST", "/api/auth/login", {"email": "admin@panelcraft.ai", "password": "admin1234"})[0], 401)
        srv.login(*ADMIN)


class LocalModeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.srv = Server()
        cls.addClassCleanup(cls.srv.stop)

    def test_works_without_login_on_this_computer(self) -> None:
        status, projects = self.srv.request("GET", "/api/projects")
        self.assertEqual(status, 200)
        self.assertIn("PRJ-BAT01", {p["id"] for p in projects})
        me = self.srv.request("GET", "/api/auth/me")[1]
        self.assertFalse(me["auth_required"])
        self.assertEqual(self.srv.request("POST", "/api/projects", project("PRJ-L1", "TENANT-KBAT"))[0], 200)

    def test_refuses_other_computers_and_other_websites(self) -> None:
        self.assertEqual(self.srv.request("GET", "/api/projects", headers={"Host": "panel.example.com"})[0], 403)  # DNS rebinding
        self.assertEqual(self.srv.request("GET", "/api/projects", headers={"X-Forwarded-For": "10.0.0.7"})[0], 403)  # behind a proxy
        evil = {"Origin": "https://evil.test"}
        self.assertEqual(self.srv.request("DELETE", "/api/projects/PRJ-BAT01", headers=evil)[0], 403)
        own = {"Origin": f"http://127.0.0.1:{self.srv.port}"}
        self.assertEqual(self.srv.request("POST", "/api/projects", project("PRJ-L2", "TENANT-KBAT"), headers=own)[0], 200)

    def test_sessions_survive_a_restart(self) -> None:
        token = self.srv.login("viewer@panelcraft.ai", "view1234")
        self.srv.halt()
        self.srv.start()
        self.assertTrue(self.srv.request("GET", "/api/auth/me", token=token)[1]["authenticated"])
        self.assertEqual(self.srv.request("POST", "/api/projects", project("PRJ-L3", "TENANT-KBAT"), token)[0], 403)

    def test_mcp_tools_that_create_and_change_projects(self) -> None:
        def tool(tool_name: str, /, **args: Any) -> dict[str, Any]:
            rpc = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool_name, "arguments": args}}
            return self.srv.request("POST", "/mcp", rpc)[1]["result"]

        self.assertTrue(tool("create_project_from_rfp", spec_text="펌프 2.2kW 3대")["isError"])  # which organization?
        made = tool("create_project_from_rfp", spec_text="3상 380V, 펌프 2.2kW 3대, 비상정지 2개소 PLe", tenant_id="TENANT-KBAT")
        self.assertFalse(made["isError"], made)
        pid = made["structuredContent"]["design_summary"]["project_id"]
        st = tool("generate_plc_interlock_st", project_id=pid, requirement_text="비상정지 시 정지")
        self.assertIn("FB_InterlockAndAlarm", st["structuredContent"]["st_code"])
        self.assertTrue(tool("switch_panel_vendor_or_standard", project_id=pid, ambient_temp_c=400)["isError"])
        trial = tool("switch_panel_vendor_or_standard", project_id=pid, preferred_vendor="Siemens", dry_run=True)["structuredContent"]
        self.assertEqual((trial["preferred_vendor"], trial["saved"]), ("Siemens", False))
        self.assertNotEqual(tool("get_panel_design_summary", project_id=pid)["structuredContent"]["preferred_vendor"], "Siemens")
        self.assertTrue(tool("add_load_unit", project_id=pid, tag="H1", name="h", load_type="heater")["isError"])  # no capacity
        added = tool("add_load_unit", project_id=pid, tag="H1", name="h", load_type="heater", power_kw=3)
        self.assertIn("[가정]", added["structuredContent"]["added_unit"]["notes"])


if __name__ == "__main__":
    unittest.main()
