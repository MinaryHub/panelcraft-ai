"""Static checks of the web page: texts, element ids and the offline file list have to match the scripts."""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FRONTEND = ROOT / "frontend"
PAGE = (FRONTEND / "index.html").read_text(encoding="utf-8")
SCRIPTS = {p.relative_to(FRONTEND).as_posix(): p.read_text(encoding="utf-8") for p in (FRONTEND / "js").rglob("*.js")}


def dictionary(lang: str) -> set[str]:
    block = re.search(rf"^  {lang}: {{\n(.*?)^  }},", SCRIPTS["js/i18n.js"], re.S | re.M).group(1)
    return set(re.findall(r"^    (\w+):", block, re.M))


class FrontendTest(unittest.TestCase):
    def test_every_text_exists_in_both_languages(self):
        en, ko = dictionary("en"), dictionary("ko")
        self.assertEqual(en, ko)
        used = set(re.findall(r'data-i18n(?:-ph)?="(\w+)"', PAGE))
        for source in SCRIPTS.values():
            used |= set(re.findall(r'\bt\("(\w+)"\)', source))
        self.assertEqual(used - en, set())

    def test_scripts_find_their_elements(self):
        ids = re.findall(r'\bid="(\w+)"', PAGE)
        self.assertEqual(len(ids), len(set(ids)), "duplicate id")
        in_views = {i for name, source in SCRIPTS.items() if "components/" in name for i in re.findall(r'\bid="(\w+)"', source)}
        for name, source in SCRIPTS.items():
            wanted = set(re.findall(r'getElementById\("(\w+)"\)', source))
            self.assertEqual(wanted - set(ids) - in_views, set(), name)

    def test_offline_list_has_every_module(self):
        worker = (FRONTEND / "sw.js").read_text(encoding="utf-8")
        for name in SCRIPTS:
            self.assertIn(f'"/{name}"', worker)

    def test_desktop_files_exist(self):
        """electron-builder falls back to its own icon without an error when a file is missing."""
        config = (ROOT / "desktop" / "electron-builder.yml").read_text(encoding="utf-8")
        named = re.findall(r"^\s*(?:icon|- from): (\S+)$", config, re.M)
        self.assertGreaterEqual(len(named), 4)
        for name in named:
            if name != "../dist/backend":  # made by PyInstaller
                self.assertTrue((ROOT / "desktop" / name).is_file(), name)


if __name__ == "__main__":
    unittest.main()
