"""Django management command to validate collected Vite frontend builds."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from django_vite_guard.checker import AppSpec, GuardOptions, verify_apps


def _load_config(static_root_override: str | None = None) -> tuple[Path, list[AppSpec], GuardOptions]:
    raw_cfg: dict[str, Any] = getattr(settings, "DJANGO_VITE_GUARD", {}) or {}
    if not isinstance(raw_cfg, dict):
        raise CommandError("settings.DJANGO_VITE_GUARD must be a dict.")

    static_root_value = static_root_override or raw_cfg.get("STATIC_ROOT") or getattr(settings, "STATIC_ROOT", None)
    if not static_root_value:
        raise CommandError(
            "STATIC_ROOT is not configured. Set settings.STATIC_ROOT, "
            "settings.DJANGO_VITE_GUARD['STATIC_ROOT'], or pass --static-root."
        )
    static_root = Path(static_root_value)

    raw_apps = raw_cfg.get("APPS")
    if not isinstance(raw_apps, list) or not raw_apps:
        raise CommandError(
            "settings.DJANGO_VITE_GUARD['APPS'] must be a non-empty list of app definitions."
        )

    apps: list[AppSpec] = []
    for item in raw_apps:
        if isinstance(item, str):
            apps.append(AppSpec(name=item, require_manifest=False))
            continue
        if not isinstance(item, dict) or not item.get("name"):
            raise CommandError(f"Invalid app definition in DJANGO_VITE_GUARD['APPS']: {item!r}")
        manifest = item.get("manifest")
        index = item.get("index")
        apps.append(
            AppSpec(
                name=str(item["name"]),
                manifest_path=Path(manifest) if manifest else None,
                index_path=Path(index) if index else None,
                require_manifest=bool(item.get("require_manifest", manifest is not None)),
            )
        )

    static_url = str(raw_cfg.get("STATIC_URL") or getattr(settings, "STATIC_URL", "/static/"))
    options = GuardOptions(
        static_url=static_url,
        check_collected_manifest=bool(raw_cfg.get("CHECK_COLLECTED_MANIFEST", True)),
        require_hashed_entries=bool(raw_cfg.get("REQUIRE_HASHED_ENTRIES", True)),
        check_localhost_urls=bool(raw_cfg.get("CHECK_LOCALHOST_URLS", True)),
        check_inline_source_maps=bool(raw_cfg.get("CHECK_INLINE_SOURCE_MAPS", True)),
        check_dynamic_chunks=bool(raw_cfg.get("CHECK_DYNAMIC_CHUNKS", True)),
    )
    return static_root, apps, options


class Command(BaseCommand):
    help = "Verify integrity of collected Vite frontend builds under STATIC_ROOT."

    def add_arguments(self, parser) -> None:
        parser.add_argument(
            "--json",
            action="store_true",
            dest="as_json",
            help="Emit machine-readable JSON report to stdout.",
        )
        parser.add_argument(
            "--static-root",
            dest="static_root",
            default=None,
            help="Override settings.STATIC_ROOT for this run.",
        )

    def handle(self, *args, **options) -> None:
        static_root, apps, guard_options = _load_config(options.get("static_root"))
        report = verify_apps(static_root, apps, guard_options)

        if options["as_json"]:
            self.stdout.write(json.dumps(report.to_dict(), indent=2))
            if not report.ok:
                raise SystemExit(1)
            return

        for name, app_report in report.apps.items():
            style = self.style.SUCCESS if app_report.status == "OK" else self.style.ERROR
            self.stdout.write(
                style(
                    f"{name}: {app_report.status} "
                    f"({app_report.refs} refs, {app_report.checked_files} files checked)"
                )
            )
            for item in app_report.missing:
                self.stdout.write(self.style.ERROR(f"  - missing: {item}"))
            for item in app_report.problems:
                self.stdout.write(self.style.ERROR(f"  - {item}"))

        if not report.ok:
            raise CommandError(
                f"Frontend asset verification failed ({len(report.failures)} issue(s))."
            )
        self.stdout.write(self.style.SUCCESS("Frontend asset integrity: OK"))
