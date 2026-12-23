"""Security hardening of the login-free local server (cross-site, headers, uploads, secrets, errors)."""

from __future__ import annotations

import importlib
import io
import logging
import os
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
import zipfile
import zlib
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from backend import security
from backend.db import DatabaseSession
from backend.engine import llm_gateway
from backend.importers import (
    _bounded_inflate,
    extract_pdf_text,
    parse_loads_file,
    read_xlsx_rows,
    validate_document_upload,
    validate_tabular_upload,
)
from backend.models import LlmConfig, Project


def _xlsx(sheet_xml: str, extra: dict[str, bytes] | None = None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("xl/worksheets/sheet1.xml", sheet_xml.encode("utf-8"))
        for name, data in (extra or {}).items():
            zf.writestr(name, data)
    return buf.getvalue()


def _sheet(rows: list[str]) -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f"<sheetData>{''.join(rows)}</sheetData></worksheet>"
    )


def _pdf(text: str, pages: int = 1) -> bytes:
    content = zlib.compress(f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode())
    page_objs = b"".join(b"%d 0 obj << /Type /Page >> endobj\n" % (10 + i) for i in range(pages))
    return (
        b"%PDF-1.4\n2 0 obj << /Type /Pages >> endobj\n" + page_objs
        + b"1 0 obj\n<< /Filter /FlateDecode >>\nstream\n" + content + b"\nendstream\nendobj\n%%EOF\n"
    )


class _ApiCase(unittest.TestCase):
    """TestClient on an isolated temp DB, with a clean security environment."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.db = Path(self._tmp.name) / "sec.db"
        self.main = importlib.import_module("backend.main")
        storage = sys.modules["backend.storage"]
        patcher = mock.patch.object(storage, "_connect", lambda db_path=None: DatabaseSession(self.db))
        patcher.start()
        self.addCleanup(patcher.stop)
        cleared = {k: v for k, v in os.environ.items() if not k.startswith(("PANELCRAFT_", "CIRCUITECT_"))}
        env = mock.patch.dict(os.environ, cleared, clear=True)
        env.start()
        self.addCleanup(env.stop)
        storage.init_db()
        # Blocked requests are logged as warnings by design; keep test output readable.
        sec_logger = logging.getLogger("backend.security")
        old_level = sec_logger.level
        sec_logger.setLevel(logging.ERROR)
        self.addCleanup(sec_logger.setLevel, old_level)
        self.client = TestClient(self.main.app)
        self.addCleanup(self.client.close)

    def set_env(self, **values: str) -> None:
        for k, v in values.items():
            os.environ[f"PANELCRAFT_{k}"] = v


class TestHostAllowlist(_ApiCase):
    def test_loopback_hosts_allowed_and_others_rejected(self) -> None:
        for host in ("localhost", "localhost:8123", "127.0.0.1:5000", "[::1]:80", "testserver"):
            res = self.client.get("/api/health", headers={"host": host})
            self.assertEqual(res.status_code, 200, host)
        res = self.client.get("/api/health", headers={"host": "evil.example:8000"})
        self.assertEqual(res.status_code, 400)
        self.assertIn("PANELCRAFT_ALLOWED_HOSTS", res.json()["detail"])
        self.assertIn("request_id", res.json())

    def test_testserver_only_for_in_process_test_client(self) -> None:
        self.assertTrue(security.is_host_allowed("testserver", "testclient"))
        self.assertFalse(security.is_host_allowed("testserver", "203.0.113.5"))
        self.assertTrue(security.is_host_allowed(None, "203.0.113.5"))

    def test_env_allowed_hosts(self) -> None:
        self.set_env(ALLOWED_HOSTS="panel.example.com, .corp.example")
        self.assertEqual(self.client.get("/api/health", headers={"host": "panel.example.com"}).status_code, 200)
        self.assertEqual(self.client.get("/api/health", headers={"host": "a.corp.example:80"}).status_code, 200)
        self.assertEqual(self.client.get("/api/health", headers={"host": "corp.example.evil"}).status_code, 400)
        self.set_env(ALLOWED_HOSTS="*")
        self.assertEqual(self.client.get("/api/health", headers={"host": "anything.test"}).status_code, 200)

    def test_legacy_env_prefix(self) -> None:
        os.environ["CIRCUITECT_ALLOWED_HOSTS"] = "legacy.example"
        self.assertEqual(self.client.get("/api/health", headers={"host": "legacy.example"}).status_code, 200)


class TestCrossSiteProtection(_ApiCase):
    TENANT = {"id": "TENANT-CSRF", "name": "CSRF Org"}

    def _tenant_ids(self) -> set[str]:
        return {t["id"] for t in self.client.get("/api/tenants").json()}

    def test_cross_origin_mutations_blocked(self) -> None:
        cases = [
            {"origin": "http://evil.example"},
            {"origin": "null"},
            {"origin": "http://testserver:8080"},  # same host, other port = other origin
            {"referer": "http://evil.example/page"},
            {"sec-fetch-site": "cross-site"},
        ]
        for headers in cases:
            res = self.client.post("/api/tenants", json=self.TENANT, headers=headers)
            self.assertEqual(res.status_code, 403, headers)
            self.assertIn("request_id", res.json())
        self.assertNotIn("TENANT-CSRF", self._tenant_ids())
        pid = self.client.get("/api/projects").json()[0]["id"]
        self.assertEqual(self.client.delete(f"/api/projects/{pid}", headers={"origin": "http://evil.example"}).status_code, 403)
        self.assertIsNotNone(self.client.get(f"/api/projects/{pid}/design").json().get("project"))
        mcp = self.client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"}, headers={"origin": "http://evil.example"})
        self.assertEqual(mcp.status_code, 403)

    def test_same_origin_and_headerless_mutations_allowed(self) -> None:
        ok = [
            {},  # curl / Electron main process / MCP clients
            {"origin": "http://testserver", "sec-fetch-site": "same-origin"},
            {"referer": "http://testserver/"},
        ]
        for i, headers in enumerate(ok):
            res = self.client.post("/api/tenants", json={**self.TENANT, "id": f"TENANT-OK{i}"}, headers=headers)
            self.assertEqual(res.status_code, 200, (headers, res.text))
        # Behind a TLS proxy the Host header has no port while Origin is https.
        res = self.client.post(
            "/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
            headers={"host": "localhost", "origin": "https://localhost"},
        )
        self.assertEqual(res.status_code, 200, res.text)
        res = self.client.post(
            "/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
            headers={"host": "127.0.0.1:43210", "origin": "http://127.0.0.1:43210"},
        )
        self.assertEqual(res.status_code, 200, res.text)

    def test_allowed_origins_env_enables_cors_and_mutations(self) -> None:
        # Default: no CORS grant for other origins.
        res = self.client.get("/api/tenants", headers={"origin": "http://evil.example"})
        self.assertEqual(res.status_code, 200)
        self.assertNotIn("access-control-allow-origin", res.headers)

        self.set_env(ALLOWED_ORIGINS="https://localhost, http://tools.example:3000")
        pre = self.client.options(
            "/api/tenants",
            headers={"origin": "http://tools.example:3000", "access-control-request-method": "POST", "access-control-request-headers": "content-type"},
        )
        self.assertEqual(pre.status_code, 200, pre.text)
        self.assertEqual(pre.headers["access-control-allow-origin"], "http://tools.example:3000")
        res = self.client.post("/api/tenants", json=self.TENANT, headers={"origin": "http://tools.example:3000"})
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(res.headers["access-control-allow-origin"], "http://tools.example:3000")
        self.assertEqual(self.client.post("/api/tenants", json=self.TENANT, headers={"origin": "http://evil.example"}).status_code, 403)

    def test_cross_site_subresource_reads_blocked_but_navigation_allowed(self) -> None:
        pid = self.client.get("/api/projects").json()[0]["id"]
        url = f"/api/projects/{pid}/export/bom_csv"
        img = self.client.get(url, headers={"sec-fetch-site": "cross-site", "sec-fetch-mode": "no-cors", "sec-fetch-dest": "image"})
        self.assertEqual(img.status_code, 403)
        nav = self.client.get(url, headers={"sec-fetch-site": "cross-site", "sec-fetch-mode": "navigate", "sec-fetch-dest": "document"})
        self.assertEqual(nav.status_code, 200)
        # The web UI itself is never blocked for cross-site navigation.
        self.assertEqual(self.client.get("/", headers={"sec-fetch-site": "cross-site", "sec-fetch-mode": "navigate"}).status_code, 200)


class TestSecurityHeaders(_ApiCase):
    def test_headers_on_html_api_svg_and_dossier(self) -> None:
        index = self.client.get("/")
        self.assertEqual(index.status_code, 200)
        for res in (index, self.client.get("/api/health"), self.client.get("/api/does-not-exist")):
            self.assertEqual(res.headers["x-content-type-options"], "nosniff")
            self.assertEqual(res.headers["x-frame-options"], "DENY")
            self.assertEqual(res.headers["referrer-policy"], "same-origin")
            self.assertIn("frame-ancestors 'none'", res.headers["content-security-policy"])
            self.assertIn("camera=()", res.headers["permissions-policy"])
        self.assertEqual(index.headers["content-security-policy"], security.APP_CSP)
        self.assertEqual(self.client.get("/api/health").headers["content-security-policy"], security.DATA_CSP)
        self.assertEqual(self.client.get("/api/health").headers["cross-origin-resource-policy"], "same-origin")
        self.assertEqual(self.client.get("/sw.js").headers["content-security-policy"], security.APP_CSP)

        pid = self.client.get("/api/projects").json()[0]["id"]
        svg = self.client.get(f"/api/projects/{pid}/export/svg?sheet=1")
        self.assertEqual(svg.headers["content-security-policy"], security.SVG_CSP)
        dossier = self.client.get(f"/api/projects/{pid}/export/dossier_html")
        self.assertEqual(dossier.status_code, 200)
        self.assertEqual(dossier.headers["content-security-policy"], security.APP_CSP)
        # The CSP allows inline styles (used by the dossier) but no inline scripts.
        self.assertNotIn("<script", dossier.text.lower())

    def test_frontend_is_compatible_with_csp(self) -> None:
        """No inline <script> bodies or inline event handlers in the shipped HTML."""
        import re

        html = (Path(self.main.FRONTEND_DIR) / "index.html").read_text(encoding="utf-8")
        for m in re.finditer(r"<script\b([^>]*)>(.*?)</script>", html, re.S | re.I):
            self.assertIn("src=", m.group(1), "inline <script> would be blocked by script-src 'self'")
            self.assertEqual(m.group(2).strip(), "")
        self.assertIsNone(re.search(r"\son[a-z]+\s*=", html, re.I), "inline event handlers are blocked by the CSP")
        self.assertNotIn("javascript:", html.lower())


class TestRequestIdAndErrors(_ApiCase):
    def test_request_id_generated_and_honoured(self) -> None:
        rid = self.client.get("/api/health").headers["x-request-id"]
        self.assertRegex(rid, r"^[0-9a-f]{32}$")
        self.assertEqual(self.client.get("/api/health", headers={"x-request-id": "trace-42.a"}).headers["x-request-id"], "trace-42.a")
        bad = self.client.get("/api/health", headers={"x-request-id": "x" * 300}).headers["x-request-id"]
        self.assertRegex(bad, r"^[0-9a-f]{32}$")

    def test_unhandled_exception_returns_json_500_and_logs(self) -> None:
        with mock.patch.object(self.main, "list_tenants", side_effect=RuntimeError("secret internals")):
            with self.assertLogs("backend.security", level="ERROR") as logs:
                res = self.client.get("/api/tenants", headers={"x-lang": "ko"})
        self.assertEqual(res.status_code, 500)
        body = res.json()
        self.assertEqual(body["request_id"], res.headers["x-request-id"])
        self.assertIn("내부 서버 오류", body["detail"])
        self.assertNotIn("secret internals", res.text)
        self.assertIn(body["request_id"], "\n".join(logs.output))
        self.assertIn("RuntimeError", "\n".join(logs.output))
        self.assertEqual(res.headers["x-content-type-options"], "nosniff")

    def test_http_exceptions_unchanged(self) -> None:
        res = self.client.get("/api/projects/NOPE/design")
        self.assertEqual(res.status_code, 404)
        self.assertEqual(res.json(), {"detail": "Project not found."})
        self.assertEqual(self.client.post("/api/projects", json={"id": "x"}).status_code, 422)


class TestHealth(_ApiCase):
    def test_health_reports_db_and_version(self) -> None:
        res = self.client.get("/api/health")
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual((body["status"], body["db"]), ("ok", "ok"))
        self.assertTrue(body["version"])
        self.assertEqual(res.headers["cache-control"], "no-store")
        with mock.patch.object(self.main, "ping_db", return_value=False):
            res = self.client.get("/api/health")
        self.assertEqual(res.status_code, 503)
        self.assertEqual(res.json()["db"], "error")

    def test_ping_db_handles_failure(self) -> None:
        storage = sys.modules["backend.storage"]
        with mock.patch.object(storage, "_connect", side_effect=OSError("down")):
            with self.assertLogs("backend.storage", level="WARNING"):
                self.assertFalse(storage.ping_db())


class TestUploads(_ApiCase):
    def _pid(self) -> str:
        return self.client.get("/api/projects").json()[0]["id"]

    def test_upload_size_limit_413(self) -> None:
        self.set_env(MAX_UPLOAD_MB="0.01")  # ~10 KB
        big = b"tag,name,type\n" + b"M1,Motor,motor\n" * 2000
        res = self.client.post(f"/api/projects/{self._pid()}/import/loads", files={"file": ("loads.csv", big, "text/csv")})
        self.assertEqual(res.status_code, 413, res.text)
        res = self.client.post("/api/import/catalog", files={"file": ("cat.csv", big, "text/csv")}, headers={"x-lang": "ko"})
        self.assertEqual(res.status_code, 413)
        self.assertIn("너무 큽니다", res.json()["detail"])
        res = self.client.post("/api/copilot/parse-pdf", files={"file": ("rfp.txt", b"x" * 50_000, "text/plain")})
        self.assertEqual(res.status_code, 413)

    def test_request_body_limit_json_and_streamed(self) -> None:
        self.set_env(MAX_REQUEST_MB="0.001")  # ~1 KB
        big = {"id": "P", "name": "x" * 5000}
        self.assertEqual(self.client.post("/api/projects", json=big).status_code, 413)

        def gen():
            for _ in range(10):
                yield b"x" * 500

        res = self.client.post("/mcp", content=gen(), headers={"content-type": "application/json"})
        self.assertEqual(res.status_code, 413, res.text)

    def test_file_type_validation(self) -> None:
        pid = self._pid()
        url = f"/api/projects/{pid}/import/loads"
        cases = [
            ("loads.xls", b"\xd0\xcf\x11\xe0", "xls"),
            ("loads.exe", b"MZ", "exe"),
            ("loads.xlsx", b"not a zip", "xlsx"),
            ("loads.csv", b"tag\x00\x00\x00", "CSV"),
        ]
        for name, data, needle in cases:
            res = self.client.post(url, files={"file": (name, data, "application/octet-stream")})
            self.assertEqual(res.status_code, 400, name)
            self.assertIn(needle, res.json()["detail"], name)
        res = self.client.post(url, files={"file": ("loads.xls", b"x", "application/vnd.ms-excel")}, headers={"x-lang": "ko"})
        self.assertIn("지원하지 않습니다", res.json()["detail"])
        res = self.client.post(url, data={"mode": "drop"}, files={"file": ("loads.csv", b"tag,name,type\nM,M,motor\n", "text/csv")})
        self.assertEqual(res.status_code, 400)

        pdf_url = "/api/copilot/parse-pdf"
        self.assertEqual(self.client.post(pdf_url, files={"file": ("rfp.pdf", b"hello", "application/pdf")}).status_code, 400)
        self.assertEqual(self.client.post(pdf_url, files={"file": ("rfp.docx", b"PK..", "application/octet-stream")}).status_code, 400)
        ok = self.client.post(pdf_url, files={"file": ("rfp.pdf", _pdf("Inverter Conveyor 2.2kW 3 units"), "application/pdf")})
        self.assertEqual(ok.status_code, 200, ok.text)

    def test_valid_csv_import_still_works(self) -> None:
        res = self.client.post(
            f"/api/projects/{self._pid()}/import/loads",
            files={"file": ("loads.csv", b"tag,name,type,kW,qty\nM1,Motor,motor,2.2,1\n", "text/csv")},
        )
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(res.json()["imported_count"], 1)

    def test_validators_directly(self) -> None:
        validate_tabular_upload("Loads.XLSX", b"PK\x03\x04")
        validate_tabular_upload("loads.csv", "\ufefftag".encode("utf-8"))
        validate_document_upload("rfp.md", "# RFP".encode())
        for fn, args in [
            (validate_tabular_upload, ("loads", b"a,b")),
            (validate_tabular_upload, ("loads.csv", b"")),
            (validate_document_upload, ("rfp.txt", b"%PDF-1.4")),
        ]:
            with self.assertRaises(ValueError):
                fn(*args)


class TestImporterGuards(unittest.TestCase):
    def test_huge_column_reference_is_ignored(self) -> None:
        data = _xlsx(_sheet([
            '<row r="1"><c r="A1" t="inlineStr"><is><t>tag</t></is></c><c r="ZZZZZZZZZZ1" t="inlineStr"><is><t>x</t></is></c></row>',
        ]))
        rows = read_xlsx_rows(data)
        self.assertEqual(rows, [["tag"]])

    def test_row_limit(self) -> None:
        rows = [f'<row r="{i}"><c r="A{i}" t="inlineStr"><is><t>v{i}</t></is></c></row>' for i in range(1, 12)]
        data = _xlsx(_sheet(rows))
        self.assertEqual(len(read_xlsx_rows(data, max_rows=20)), 11)
        with self.assertRaises(ValueError) as ctx:
            read_xlsx_rows(data, max_rows=5)
        self.assertIn("Too many rows", str(ctx.exception))
        with mock.patch.dict(os.environ, {"PANELCRAFT_IMPORT_MAX_ROWS": "3"}):
            with self.assertRaises(ValueError):
                parse_loads_file("loads.csv", b"tag,name,type\n" + b"M,M,motor\n" * 5)

    def test_xml_entities_rejected(self) -> None:
        bomb = (
            '<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY lol "lol"><!ENTITY lol2 "&lol;&lol;&lol;">]>'
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
            '<row r="1"><c r="A1" t="inlineStr"><is><t>&lol2;</t></is></c></row></sheetData></worksheet>'
        )
        with self.assertRaises(ValueError) as ctx:
            read_xlsx_rows(_xlsx(bomb))
        self.assertIn("DTD", str(ctx.exception))

    def test_decompression_bomb_member_rejected(self) -> None:
        data = _xlsx(_sheet([]), extra={"xl/sharedStrings.xml": b"<sst>" + b" " * 200_000 + b"</sst>"})
        with mock.patch("backend.importers.XLSX_MAX_MEMBER_BYTES", 100_000):
            with self.assertRaises(ValueError) as ctx:
                read_xlsx_rows(data)
        self.assertIn("too large", str(ctx.exception))

    def test_pdf_page_limit_and_text_cap(self) -> None:
        self.assertIn("Conveyor", extract_pdf_text(_pdf("Conveyor", pages=3), max_pages=5))
        with self.assertRaises(ValueError):
            extract_pdf_text(_pdf("Conveyor", pages=3), max_pages=2)
        with mock.patch.dict(os.environ, {"PANELCRAFT_PDF_MAX_PAGES": "1"}):
            with self.assertRaises(ValueError):
                extract_pdf_text(_pdf("Conveyor", pages=2))
        self.assertLessEqual(len(extract_pdf_text(b"a" * 300_000)), 200_000)

    def test_pdf_scan_is_linear_and_inflate_bounded(self) -> None:
        hostile = b"%PDF-1.4\n" + b"stream\nxx" * 200_000  # unterminated streams
        t0 = time.perf_counter()
        self.assertEqual(extract_pdf_text(hostile), "")
        self.assertLess(time.perf_counter() - t0, 2.0)
        bomb = zlib.compress(b"\0" * (8 * 1024 * 1024))
        self.assertEqual(len(_bounded_inflate(bomb, 1024)), 1024)
        self.assertIsNone(_bounded_inflate(b"not zlib", 1024))


class TestLlmSecrets(_ApiCase):
    KEY = "sk-proj-ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"

    def _stored_key(self) -> str:
        return sys.modules["backend.storage"].get_llm_config().api_key

    def _save(self, **overrides) -> dict:
        cfg = {"provider": "openai_compat", "base_url": "https://api.openai.com/v1", "model": "gpt-4o-mini", "api_key": self.KEY}
        cfg.update(overrides)
        res = self.client.post("/api/llm/config", json=cfg)
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()

    def test_key_is_masked_and_preserved(self) -> None:
        saved = self._save()
        self.assertEqual(saved["api_key"], "sk-…6789")
        self.assertTrue(saved["has_api_key"])
        got = self.client.get("/api/llm/config").json()
        self.assertNotIn(self.KEY, str(got))
        self.assertEqual(got["api_key"], "sk-…6789")

        # The unchanged UI posts back the masked value (or an empty field): keep the key.
        self._save(api_key=got["api_key"], model="gpt-4.1")
        self.assertEqual(self._stored_key(), self.KEY)
        self._save(api_key="")
        self.assertEqual(self._stored_key(), self.KEY)
        # A new real key replaces it.
        self._save(api_key="sk-other-key-000000000000")
        self.assertEqual(self._stored_key(), "sk-other-key-000000000000")
        # Explicit clear.
        cleared = self._save(api_key="", clear_api_key=True)
        self.assertEqual((cleared["api_key"], cleared["has_api_key"]), ("", False))
        self.assertEqual(self._stored_key(), "")

    def test_masked_key_not_sent_to_a_different_endpoint(self) -> None:
        self._save()
        moved = self._save(api_key="sk-…6789", base_url="https://attacker.example/v1")
        self.assertFalse(moved["has_api_key"])
        self.assertEqual(self._stored_key(), "")

    def test_test_endpoint_uses_stored_key_for_same_endpoint_only(self) -> None:
        self._save()
        seen: list[LlmConfig] = []
        with mock.patch.object(self.main, "test_llm_connection", side_effect=lambda c: seen.append(c) or {"ok": True}):
            self.client.post("/api/llm/test", json={"provider": "openai_compat", "base_url": "https://api.openai.com/v1/", "api_key": "sk-…6789"})
            self.client.post("/api/llm/test", json={"provider": "openai_compat", "base_url": "http://attacker.example", "api_key": "sk-…6789"})
        self.assertEqual(seen[0].api_key, self.KEY)
        self.assertEqual(seen[1].api_key, "")

    def test_base_url_scheme_restricted(self) -> None:
        for url in ("file:///etc/passwd", "ftp://host/x", "localhost:11434", "http://user:pw@host"):
            res = self.client.post("/api/llm/config", json={"provider": "ollama", "base_url": url})
            self.assertEqual(res.status_code, 400, url)
            res = self.client.post("/api/llm/test", json={"provider": "ollama", "base_url": url})
            self.assertEqual(res.status_code, 400, url)
        self.assertEqual(self.client.post("/api/llm/config", json={"provider": "ollama", "base_url": "http://localhost:11434"}).status_code, 200)
        self.assertIsNotNone(llm_gateway.llm_base_url_error("gopher://x"))
        data, label = llm_gateway.call_llm_json(LlmConfig(provider="ollama", base_url="file:///etc/passwd"), "s", "u")
        self.assertIsNone(data)
        self.assertIn("invalid", label)

    def test_gateway_refuses_redirects_and_redacts_key(self) -> None:
        req = urllib.request.Request("https://api.example/v1/chat/completions", headers={"Authorization": "Bearer k"})
        with self.assertRaises(urllib.error.HTTPError):
            llm_gateway._NoRedirect().redirect_request(req, None, 302, "Found", {}, "https://evil.example/")
        cfg = LlmConfig(provider="openai_compat", api_key="sk-secret-value-123")
        self.assertNotIn("sk-secret-value-123", llm_gateway._safe_error(RuntimeError("echo sk-secret-value-123"), cfg))

    def test_mask_helpers(self) -> None:
        self.assertEqual(security.mask_secret(""), "")
        self.assertEqual(security.mask_secret("short"), "…")
        self.assertTrue(security.is_masked_placeholder("…"))
        self.assertTrue(security.is_masked_placeholder("••••"))
        self.assertFalse(security.is_masked_placeholder("sk-real"))
        self.assertFalse(security.is_masked_placeholder(""))


class TestOtherHardening(_ApiCase):
    def test_project_id_and_load_count_validation(self) -> None:
        for bad in ("..\\..\\evil", "a/b", "x\x01", " ", "x" * 200):
            res = self.client.post("/api/projects", json={"id": bad, "name": "n"})
            self.assertEqual(res.status_code, 400, repr(bad))
        self.set_env(MAX_PROJECT_LOADS="2")
        loads = [{"id": f"l{i}", "tag": f"T{i}", "name": "n", "load_type": "heater", "power_kw": 1} for i in range(3)]
        res = self.client.post("/api/projects", json={"id": "PRJ-MANY", "name": "n", "loads": loads})
        self.assertEqual(res.status_code, 400)
        self.assertIn("Too many loads", res.json()["detail"])

    def test_zip_entries_cannot_escape(self) -> None:
        storage = sys.modules["backend.storage"]
        storage.save_project(Project(id="..\\..\\evil", name="legacy"))
        from backend.exporters import export_full_package_zip

        design = self.main.compute_full_design(storage.get_project("..\\..\\evil"))
        with zipfile.ZipFile(io.BytesIO(export_full_package_zip(design))) as zf:
            for name in zf.namelist():
                self.assertNotIn("\\", name)
                self.assertFalse(any(part == ".." for part in name.split("/")), name)

    def test_copilot_text_bounds(self) -> None:
        self.assertEqual(self.client.post("/api/copilot/parse", json={"prompt": "x" * 200_001}).status_code, 422)
        self.assertEqual(self.client.post("/api/copilot/parse", json={"prompt": "Inverter conveyor 2.2kW 3 units"}).status_code, 200)

    def test_mcp_batch_limit(self) -> None:
        batch = [{"jsonrpc": "2.0", "id": i, "method": "ping"} for i in range(51)]
        self.assertEqual(self.client.post("/mcp", json=batch).status_code, 400)
        self.assertEqual(self.client.post("/mcp", json=batch[:3]).status_code, 200)
        self.assertEqual(self.client.post("/mcp", content=b"{not json", headers={"content-type": "application/json"}).json()["error"]["code"], -32700)

    def test_updater_caps_response_size(self) -> None:
        from backend import updater
        from backend.models import UpdateConfig

        class _Resp:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self, n=-1):
                return b"[" + b" " * (n if n > 0 else 10)

        with mock.patch.object(updater.urllib.request, "urlopen", return_value=_Resp()):
            res = updater.check_github_updates(UpdateConfig(github_repo="MinaryHub/panelcraft-ai"))
        self.assertEqual(res.status, "check_failed")


if __name__ == "__main__":
    unittest.main()
