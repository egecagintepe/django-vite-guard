"""Unit tests for the pure-Python django_vite_guard.checker module."""

from __future__ import annotations

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from django_vite_guard import AppSpec, GuardOptions, verify_apps


def _create_valid_app(
    root: Path,
    app_name: str = "web",
    *,
    static_url: str = "/static/",
    js_name: str = "index-Abc12345.js",
    css_name: str = "index-Def67890.css",
    js_body: str = "console.log('ready');",
    css_body: str = "body { display: block; }",
    manifest_dir: str = ".vite",
) -> tuple[Path, Path]:
    app_root = root / app_name
    assets = app_root / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    (assets / js_name).write_text(js_body, encoding="utf-8")
    (assets / css_name).write_text(css_body, encoding="utf-8")

    html = (
        "<!doctype html><html><head>"
        f'<link rel="stylesheet" href="{static_url}{app_name}/assets/{css_name}">'
        f'<script type="module" src="{static_url}{app_name}/assets/{js_name}"></script>'
        "</head><body></body></html>"
    )
    (app_root / "index.html").write_text(html, encoding="utf-8")

    manifest_path = root / f"{app_name}_dist" / manifest_dir / "manifest.json"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(
        json.dumps(
            {
                "src/main.js": {
                    "file": f"assets/{js_name}",
                    "isEntry": True,
                    "css": [f"assets/{css_name}"],
                }
            }
        ),
        encoding="utf-8",
    )
    return app_root, manifest_path


class CheckerTests(unittest.TestCase):
    def test_valid_build_passes(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _, manifest = _create_valid_app(root)
            report = verify_apps(root, [AppSpec(name="web", manifest_path=manifest)])
        self.assertTrue(report.ok)
        self.assertEqual(report.apps["web"].status, "OK")
        self.assertEqual(report.apps["web"].refs, 2)
        self.assertEqual(report.apps["web"].checked_files, 2)

    def test_missing_index_fails(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            app_root, manifest = _create_valid_app(root)
            (app_root / "index.html").unlink()
            report = verify_apps(root, [AppSpec(name="web", manifest_path=manifest)])
        self.assertFalse(report.ok)
        self.assertIn("index.html is missing", report.apps["web"].problems)

    def test_empty_index_fails(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            app_root, manifest = _create_valid_app(root)
            (app_root / "index.html").write_text("   \n", encoding="utf-8")
            report = verify_apps(root, [AppSpec(name="web", manifest_path=manifest)])
        self.assertFalse(report.ok)
        self.assertIn("index.html is empty", report.apps["web"].problems)

    def test_missing_asset_fails(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            app_root, manifest = _create_valid_app(root)
            (app_root / "assets" / "index-Def67890.css").unlink()
            report = verify_apps(root, [AppSpec(name="web", manifest_path=manifest)])
        self.assertFalse(report.ok)
        self.assertIn("/static/web/assets/index-Def67890.css", report.apps["web"].missing)

    def test_empty_asset_fails(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            app_root, manifest = _create_valid_app(root, css_body="")
            report = verify_apps(root, [AppSpec(name="web", manifest_path=manifest)])
        self.assertFalse(report.ok)
        self.assertTrue(
            any("Empty asset" in p or "Empty manifest asset" in p for p in report.apps["web"].problems)
        )

    def test_manifest_entry_mismatch_fails(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _, manifest = _create_valid_app(root)
            manifest.write_text(
                json.dumps({"src/main.js": {"file": "assets/index-Other999.js", "isEntry": True}}),
                encoding="utf-8",
            )
            report = verify_apps(root, [AppSpec(name="web", manifest_path=manifest)])
        self.assertFalse(report.ok)
        self.assertTrue(
            any("do not match Vite manifest" in p for p in report.apps["web"].problems)
        )

    def test_manifest_dist_directory_resolution_passes(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _, manifest = _create_valid_app(root, manifest_dir=".vite")
            dist_dir = manifest.parent.parent
            report = verify_apps(root, [AppSpec(name="web", manifest_path=dist_dir)])
        self.assertTrue(report.ok)

    def test_collected_staticfiles_manifest_pass_and_fail(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            app_root, manifest = _create_valid_app(root)
            (app_root / "assets" / "index-Abc12345.fp1.js").write_text("ok", encoding="utf-8")
            (app_root / "assets" / "index-Def67890.fp1.css").write_text("ok", encoding="utf-8")
            (root / "staticfiles.json").write_text(
                json.dumps(
                    {
                        "paths": {
                            "web/assets/index-Abc12345.js": "web/assets/index-Abc12345.fp1.js",
                            "web/assets/index-Def67890.css": "web/assets/index-Def67890.fp1.css",
                        }
                    }
                ),
                encoding="utf-8",
            )
            ok_report = verify_apps(root, [AppSpec(name="web", manifest_path=manifest)])
            self.assertTrue(ok_report.ok)

            (root / "staticfiles.json").write_text(
                json.dumps({"paths": {"web/assets/index-Abc12345.js": "web/assets/missing.js"}}),
                encoding="utf-8",
            )
            fail_report = verify_apps(root, [AppSpec(name="web", manifest_path=manifest)])
            self.assertFalse(fail_report.ok)
            self.assertTrue(any("staticfiles.json" in p for p in fail_report.apps["web"].problems))

    def test_missing_dynamic_chunk_fails_and_present_passes(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            app_root, manifest = _create_valid_app(
                root, js_body='const load = () => import("./lazy-Xyz98765.js");'
            )
            fail_report = verify_apps(root, [AppSpec(name="web", manifest_path=manifest)])
            self.assertFalse(fail_report.ok)
            self.assertIn("/static/web/assets/lazy-Xyz98765.js", fail_report.apps["web"].missing)

            (app_root / "assets" / "lazy-Xyz98765.js").write_text("export default 1;", encoding="utf-8")
            ok_report = verify_apps(root, [AppSpec(name="web", manifest_path=manifest)])
            self.assertTrue(ok_report.ok)
            self.assertEqual(ok_report.apps["web"].checked_files, 3)

    def test_unhashed_entry_fails_and_can_be_disabled(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _, manifest = _create_valid_app(root, js_name="index.js", css_name="style.css")
            fail_report = verify_apps(root, [AppSpec(name="web", manifest_path=manifest)])
            self.assertFalse(fail_report.ok)
            self.assertTrue(any("Unhashed entry asset" in p for p in fail_report.apps["web"].problems))

            ok_report = verify_apps(
                root,
                [AppSpec(name="web", manifest_path=manifest)],
                options=GuardOptions(require_hashed_entries=False),
            )
            self.assertTrue(ok_report.ok)

    def test_localhost_url_fails_but_inert_sentinel_passes(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _, manifest = _create_valid_app(
                root, js_body='fetch("http://127.0.0.1:8000/api/items");'
            )
            fail_report = verify_apps(root, [AppSpec(name="web", manifest_path=manifest)])
            self.assertFalse(fail_report.ok)
            self.assertTrue(any("Localhost URL found" in p for p in fail_report.apps["web"].problems))

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _, manifest = _create_valid_app(
                root,
                js_body='function createHref(){ return new URL("http://localhost"); }',
            )
            ok_report = verify_apps(root, [AppSpec(name="web", manifest_path=manifest)])
            self.assertTrue(ok_report.ok)

    def test_inline_source_map_fails(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _, manifest = _create_valid_app(
                root, js_body="console.log(1);\n//# sourceMappingURL=data:application/json;base64,e30="
            )
            report = verify_apps(root, [AppSpec(name="web", manifest_path=manifest)])
        self.assertFalse(report.ok)
        self.assertTrue(any("Inline source map found" in p for p in report.apps["web"].problems))

    def test_path_escaping_app_directory_fails(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _, manifest = _create_valid_app(
                root, js_body='import("./../../other/secret-Abc12345.js");'
            )
            report = verify_apps(root, [AppSpec(name="web", manifest_path=manifest)])
        self.assertFalse(report.ok)
        self.assertTrue(any("escapes app directory" in p for p in report.apps["web"].problems))

    def test_manifest_path_escape_fails(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _, manifest = _create_valid_app(root)
            manifest.write_text(
                json.dumps(
                    {
                        "src/main.js": {
                            "file": "assets/index-Abc12345.js",
                            "isEntry": True,
                            "assets": ["../../outside.txt"],
                        }
                    }
                ),
                encoding="utf-8",
            )
            report = verify_apps(root, [AppSpec(name="web", manifest_path=manifest)])
        self.assertFalse(report.ok)
        self.assertTrue(any("escapes app directory" in p for p in report.apps["web"].problems))

    def test_custom_static_url_passes(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _, manifest = _create_valid_app(root, static_url="/assets/")
            report = verify_apps(
                root,
                [AppSpec(name="web", manifest_path=manifest)],
                options=GuardOptions(static_url="/assets/"),
            )
        self.assertTrue(report.ok)

    def test_full_cdn_static_url_passes(self) -> None:
        cdn_url = "https://cdn.example.com/static/"
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _, manifest = _create_valid_app(root, static_url=cdn_url)
            report = verify_apps(
                root,
                [AppSpec(name="web", manifest_path=manifest)],
                options=GuardOptions(static_url=cdn_url),
            )
        self.assertTrue(report.ok, msg=f"Unexpected failures: {report.failures}")
        self.assertEqual(report.apps["web"].refs, 2)

    def test_word_like_hyphenated_entry_fails_hash_check(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _, manifest = _create_valid_app(
                root, js_name="main-application.js", css_name="theme-styles.css"
            )
            report = verify_apps(root, [AppSpec(name="web", manifest_path=manifest)])
        self.assertFalse(report.ok)
        self.assertTrue(
            any("main-application.js" in p for p in report.apps["web"].problems),
            msg=f"Expected unhashed failure for main-application.js, got: {report.apps['web'].problems}",
        )

    def test_backtick_dynamic_chunk_checked_and_interpolated_skipped(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            app_root, manifest = _create_valid_app(
                root,
                js_body=(
                    "const a = () => import(`./lazy-Qrs12345.js`);"
                    "const b = (name) => import(`./${name}-Abc12345.js`);"
                ),
            )
            fail_report = verify_apps(root, [AppSpec(name="web", manifest_path=manifest)])
            self.assertFalse(fail_report.ok)
            self.assertIn("/static/web/assets/lazy-Qrs12345.js", fail_report.apps["web"].missing)
            self.assertFalse(
                any("${name}" in item for item in fail_report.apps["web"].missing),
                msg=f"Interpolated chunk should be skipped: {fail_report.apps['web'].missing}",
            )

            (app_root / "assets" / "lazy-Qrs12345.js").write_text("export default 1;", encoding="utf-8")
            ok_report = verify_apps(root, [AppSpec(name="web", manifest_path=manifest)])
            self.assertTrue(ok_report.ok, msg=f"Unexpected failures: {ok_report.failures}")


if __name__ == "__main__":
    unittest.main()
