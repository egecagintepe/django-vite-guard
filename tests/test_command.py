"""Integration tests for the Django vite_guard management command."""

from __future__ import annotations

from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import django
from django.conf import settings
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import override_settings

if not settings.configured:
    settings.configure(
        INSTALLED_APPS=["django_vite_guard"],
        STATIC_URL="/static/",
        STATIC_ROOT=None,
    )
    django.setup()


def _setup_fixture(root: Path, *, js_body: str = "console.log('ok');") -> Path:
    app_root = root / "frontend"
    assets = app_root / "assets"
    assets.mkdir(parents=True)
    (assets / "main-Abc12345.js").write_text(js_body, encoding="utf-8")
    (app_root / "index.html").write_text(
        '<script type="module" src="/static/frontend/assets/main-Abc12345.js"></script>',
        encoding="utf-8",
    )
    manifest = root / "dist" / ".vite" / "manifest.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(
        json.dumps({"src/main.js": {"file": "assets/main-Abc12345.js", "isEntry": True}}),
        encoding="utf-8",
    )
    return manifest


class ManagementCommandTests(unittest.TestCase):
    def test_command_passes_text_and_json(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest = _setup_fixture(root)
            with override_settings(
                STATIC_ROOT=root,
                DJANGO_VITE_GUARD={"APPS": [{"name": "frontend", "manifest": manifest}]},
            ):
                out = StringIO()
                call_command("vite_guard", stdout=out)
                self.assertIn("frontend: OK", out.getvalue())

                json_out = StringIO()
                call_command("vite_guard", "--json", stdout=json_out)
                payload = json.loads(json_out.getvalue())
                self.assertEqual(payload["frontend"]["status"], "OK")

    def test_command_fails_with_command_error_and_json_exit_code(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest = _setup_fixture(root, js_body='fetch("http://localhost:3000/api")')
            with override_settings(
                STATIC_ROOT=root,
                DJANGO_VITE_GUARD={"APPS": [{"name": "frontend", "manifest": manifest}]},
            ):
                with self.assertRaises(CommandError):
                    call_command("vite_guard", stdout=StringIO())

                json_out = StringIO()
                with self.assertRaises(SystemExit) as ctx:
                    call_command("vite_guard", "--json", stdout=json_out)
                self.assertEqual(ctx.exception.code, 1)
                payload = json.loads(json_out.getvalue())
                self.assertEqual(payload["frontend"]["status"], "FAIL")

    def test_command_static_root_override(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest = _setup_fixture(root)
            with override_settings(
                STATIC_ROOT=None,
                DJANGO_VITE_GUARD={"APPS": [{"name": "frontend", "manifest": manifest}]},
            ):
                out = StringIO()
                call_command("vite_guard", "--static-root", str(root), stdout=out)
                self.assertIn("frontend: OK", out.getvalue())

    def test_command_missing_config_raises(self) -> None:
        with override_settings(STATIC_ROOT=None, DJANGO_VITE_GUARD={}):
            with self.assertRaises(CommandError):
                call_command("vite_guard", stdout=StringIO())


if __name__ == "__main__":
    unittest.main()
