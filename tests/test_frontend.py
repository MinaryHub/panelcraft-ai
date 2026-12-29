"""Checks of the web interface that do not need a browser. Run: python -m unittest tests.test_frontend"""

from __future__ import annotations

import ast
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FRONTEND = ROOT / "frontend"
#: Not shown in the interface: a start-up error, and a text that is part of "Please sign in again: …".
INTERNAL = ("PANELCRAFT_JWT_SECRET is", "phases must be", "The account or session is no longer valid")
#: Modules whose errors reach the user of the interface.
USER_FACING = [
    "backend/auth.py", "backend/importers.py", "backend/models.py", "backend/engine/macros.py", "backend/engine/llm_gateway.py",
    "backend/api/auth_routes.py", "backend/api/deps.py", "backend/api/project_routes.py",
    "backend/api/system_routes.py", "backend/api/workspace_routes.py",
]


def server_messages() -> set[str]:
    """Literal texts of raised errors and import remarks. A placeholder becomes "7"."""

    def text_of(node: ast.AST) -> str:
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value
        if isinstance(node, ast.JoinedStr):
            return "".join(str(v.value) if isinstance(v, ast.Constant) else "7" for v in node.values)
        if isinstance(node, ast.BinOp):
            return text_of(node.left)
        return ""

    found: set[str] = set()
    for name in USER_FACING:
        for node in ast.walk(ast.parse((ROOT / name).read_text(encoding="utf-8"))):
            raised = isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call)
            call = node.exc if raised else node  # type: ignore[union-attr]
            remark = isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and ast.unparse(call.func) == "warnings.append"
            if isinstance(call, ast.Call) and (raised or remark):
                found.update(text for text in map(text_of, call.args) if " " in text and not text.startswith(INTERNAL))
    return found


class FrontendTest(unittest.TestCase):
    def test_service_worker_knows_every_file(self) -> None:
        worker = (FRONTEND / "sw.js").read_text(encoding="utf-8")
        shell = set(re.findall(r'^  "(/[^"]*)",$', worker, re.M))
        modules = {f"/{path.relative_to(FRONTEND).as_posix()}" for path in (FRONTEND / "js").rglob("*.js")}
        self.assertEqual({entry for entry in shell if entry.startswith("/js/")}, modules)
        for entry in shell - {"/"}:
            self.assertTrue((FRONTEND / entry[1:]).is_file(), entry)

    def test_versions_agree(self) -> None:
        version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
        self.assertIn(f'"panelcraft-ai-v{version}"', (FRONTEND / "sw.js").read_text(encoding="utf-8"))
        for package in ("desktop/package.json", "mobile/package.json"):
            self.assertEqual(json.loads((ROOT / package).read_text(encoding="utf-8"))["version"], version, package)

    def test_page_works_with_the_content_security_policy(self) -> None:
        page = (FRONTEND / "index.html").read_text(encoding="utf-8")
        self.assertNotRegex(page, r"<script(?![^>]*\bsrc=)|\son\w+=|https?://")

    @unittest.skipUnless(shutil.which("node"), "Node.js is not installed")
    def test_server_messages_have_a_korean_wording(self) -> None:
        messages = sorted(server_messages())
        self.assertGreater(len(messages), 40)
        script = f"""
            globalThis.localStorage = {{ getItem: () => "ko" }};
            globalThis.document = {{ documentElement: {{}} }};
            const {{ serverMessage }} = await import({json.dumps((FRONTEND / "js/messages.js").as_uri())});
            console.log(JSON.stringify({json.dumps(messages)}.filter((m) => !/[가-힣]/.test(serverMessage(m)))));
        """
        run = subprocess.run(
            ["node", "--input-type=module", "--no-warnings", "-e", script],
            capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(json.loads(run.stdout), [])


if __name__ == "__main__":
    unittest.main()
