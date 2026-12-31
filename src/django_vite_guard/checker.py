"""Pure Python integrity checker for built Vite frontend assets in Django deployments."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path, PurePosixPath
import re
from typing import Any, Mapping, Sequence
from urllib.parse import urlsplit

ENTRY_RE = re.compile(r"\.(?:m?js|css)(?:[?#].*)?$", re.IGNORECASE)
HASHED_ENTRY_RE = re.compile(
    r"(?:-|\.)(?P<hash>[A-Za-z0-9_-]{6,})\.(?:m?js|css)$",
    re.IGNORECASE,
)
RELATIVE_CHUNK_RE = re.compile(
    r"""(?P<quote>["'`])(?P<path>\./[^"'`]+\.(?:m?js|css|wasm))(?P=quote)"""
)
FORBIDDEN_URL_RE = re.compile(r"https?://(?:localhost|127\.0\.0\.1)(?::\d+)?", re.IGNORECASE)
INERT_LOCALHOST_SENTINELS = (
    "No window.location.(origin|href) available to create URL",
    "createHref",
    "WorkerGlobalScope",
)
TEXT_SCAN_SUFFIXES = frozenset({".js", ".mjs", ".css"})


@dataclass(frozen=True)
class AppSpec:
    """Configuration for a single Vite-built frontend application."""

    name: str
    manifest_path: Path | None = None
    index_path: Path | None = None
    require_manifest: bool = True

    def __post_init__(self) -> None:
        cleaned = self.name.strip().strip("/")
        if not cleaned or ".." in cleaned.split("/") or "\\" in cleaned:
            raise ValueError(f"Invalid app name: {self.name!r}")
        object.__setattr__(self, "name", cleaned)


@dataclass(frozen=True)
class GuardOptions:
    """Options controlling which checks are enforced."""

    static_url: str = "/static/"
    check_collected_manifest: bool = True
    require_hashed_entries: bool = True
    check_localhost_urls: bool = True
    check_inline_source_maps: bool = True
    check_dynamic_chunks: bool = True

    @property
    def normalized_static_url(self) -> str:
        url = (self.static_url or "/static/").strip()
        if not url.startswith("/"):
            parsed = urlsplit(url)
            url = parsed.path or "/static/"
        if not url.endswith("/"):
            url += "/"
        return url

    @property
    def normalized_static_base(self) -> str | None:
        raw = (self.static_url or "").strip()
        parsed = urlsplit(raw)
        if parsed.scheme and parsed.netloc:
            path = parsed.path or "/"
            if not path.endswith("/"):
                path += "/"
            return f"{parsed.scheme}://{parsed.netloc}{path}"
        return None


@dataclass
class AppReport:
    """Verification report for one frontend app."""

    app: str
    index: str
    refs: int = 0
    checked_files: int = 0
    missing: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    status: str = "OK"

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "refs": self.refs,
            "checked_files": self.checked_files,
            "missing": self.missing,
            "problems": self.problems,
            "status": self.status,
        }


@dataclass
class VerificationReport:
    """Aggregate verification report across all configured apps."""

    apps: dict[str, AppReport] = field(default_factory=dict)
    failures: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.failures

    def to_dict(self) -> dict[str, Any]:
        return {name: report.to_dict() for name, report in self.apps.items()}


def _clean_ref(ref: str) -> str:
    return urlsplit(ref).path


def _is_safe_relative_path(raw: str) -> bool:
    if not raw or "\\" in raw or raw.startswith("/"):
        return False
    parts = PurePosixPath(raw).parts
    return bool(parts) and ".." not in parts


def _contains_runtime_localhost(text: str) -> bool:
    """Return True if text contains a localhost URL outside known inert library fallbacks."""
    for match in FORBIDDEN_URL_RE.finditer(text):
        window = text[max(0, match.start() - 200) : min(len(text), match.end() + 300)]
        if any(sentinel in window for sentinel in INERT_LOCALHOST_SENTINELS):
            continue
        return True
    return False


def _is_hashed_entry(filename: str) -> bool:
    """Return True if filename ends with a likely bundler hash (not a plain word suffix)."""
    match = HASHED_ENTRY_RE.search(filename)
    if not match:
        return False
    token = match.group("hash")
    has_digit = any(ch.isdigit() for ch in token)
    has_upper = any(ch.isupper() for ch in token)
    has_lower = any(ch.islower() for ch in token)
    return has_digit or (has_upper and has_lower)


def _prefix_pattern(static_url: str, app_name: str, static_base: str | None = None) -> str:
    rel_prefix = re.escape(f"{static_url}{app_name}/")
    if static_base:
        abs_prefix = re.escape(f"{static_base}{app_name}/")
        return f"(?:{abs_prefix}|{rel_prefix})"
    return rel_prefix


def _build_asset_regex(static_url: str, app_name: str, static_base: str | None = None) -> re.Pattern[str]:
    prefix = _prefix_pattern(static_url, app_name, static_base)
    return re.compile(rf"""{prefix}[^"'\s<>)]+""")


def _build_script_src_regex(static_url: str, app_name: str, static_base: str | None = None) -> re.Pattern[str]:
    prefix = _prefix_pattern(static_url, app_name, static_base)
    return re.compile(
        rf"""<script\b[^>]*\bsrc=["'](?P<src>{prefix}[^"']+)["']""",
        re.IGNORECASE,
    )


def _resolve_manifest_candidate(manifest_path: Path) -> Path:
    """If given a directory (e.g. dist/), check manifest.json then .vite/manifest.json."""
    if manifest_path.is_dir():
        root_manifest = manifest_path / "manifest.json"
        if root_manifest.is_file():
            return root_manifest
        return manifest_path / ".vite" / "manifest.json"
    return manifest_path


def _load_collected_manifest(
    static_root: Path,
    failures: list[str],
) -> Mapping[str, str] | None:
    collected_manifest = static_root / "staticfiles.json"
    if not collected_manifest.is_file():
        return None
    try:
        parsed = json.loads(collected_manifest.read_text(encoding="utf-8"))
        paths = parsed.get("paths")
        if not isinstance(paths, dict):
            failures.append("staticfiles.json is invalid: missing 'paths' object")
            return None
        return paths
    except (OSError, json.JSONDecodeError, AttributeError):
        failures.append("staticfiles.json is invalid JSON")
        return None


def _check_manifest(
    *,
    app: AppSpec,
    app_root: Path,
    html: str,
    static_url: str,
    script_src_re: re.Pattern[str],
    missing: list[str],
    problems: list[str],
) -> None:
    if app.manifest_path is None:
        if app.require_manifest:
            problems.append("Vite manifest path is not configured")
        return

    manifest_file = _resolve_manifest_candidate(app.manifest_path)
    if not manifest_file.is_file():
        problems.append(f"Vite manifest not found: {manifest_file}")
        return

    try:
        manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        problems.append(f"Vite manifest is invalid JSON: {manifest_file}")
        return

    if not isinstance(manifest, dict) or not manifest:
        problems.append(f"Vite manifest is empty or not an object: {manifest_file}")
        return

    app_url_prefix = f"{static_url}{app.name}/"
    app_root_resolved = app_root.resolve()

    entry_files: set[str] = set()
    for key, item in manifest.items():
        if not isinstance(item, dict):
            problems.append(f"Invalid manifest entry: {key}")
            continue

        chunk_file = item.get("file")
        if isinstance(chunk_file, str):
            if not _is_safe_relative_path(chunk_file):
                problems.append(f"Path escapes app directory: {chunk_file}")
            else:
                chunk_path = (app_root / chunk_file).resolve()
                if not chunk_path.is_relative_to(app_root_resolved):
                    problems.append(f"Path escapes app directory: {chunk_file}")
                elif not chunk_path.is_file():
                    missing.append(f"{app_url_prefix}{chunk_file}")
                elif chunk_path.stat().st_size <= 0:
                    problems.append(f"Empty manifest asset: {app_url_prefix}{chunk_file}")
                if item.get("isEntry"):
                    entry_files.add(f"{app_url_prefix}{chunk_file}")

        for field_name in ("css", "assets"):
            extra_files = item.get(field_name, [])
            if not isinstance(extra_files, list) or any(not isinstance(v, str) for v in extra_files):
                problems.append(f"Invalid '{field_name}' list in manifest entry: {key}")
                continue
            for rel in extra_files:
                if not _is_safe_relative_path(rel):
                    problems.append(f"Path escapes app directory: {rel}")
                    continue
                target = (app_root / rel).resolve()
                if not target.is_relative_to(app_root_resolved):
                    problems.append(f"Path escapes app directory: {rel}")
                elif not target.is_file():
                    missing.append(f"{app_url_prefix}{rel}")
                elif target.stat().st_size <= 0:
                    problems.append(f"Empty manifest asset: {app_url_prefix}{rel}")

    html_js_entries = {
        _clean_ref(match.group("src"))
        for match in script_src_re.finditer(html)
    }
    if not html_js_entries:
        problems.append("No module/script entry found in index.html matching static prefix")
    elif not html_js_entries.issubset(entry_files):
        mismatched = sorted(html_js_entries - entry_files)
        problems.append(
            f"index.html script entries do not match Vite manifest: {', '.join(mismatched)}"
        )


def verify_app(
    static_root: Path,
    app: AppSpec,
    options: GuardOptions | None = None,
    collected_paths: Mapping[str, str] | None = None,
) -> AppReport:
    """Verify a single collected Vite app under ``static_root``."""
    opts = options or GuardOptions()
    static_url = opts.normalized_static_url
    static_base = opts.normalized_static_base
    static_root_resolved = static_root.resolve()
    app_root = static_root / app.name
    app_root_resolved = app_root.resolve()
    index_path = app.index_path or (app_root / "index.html")

    report = AppReport(app=app.name, index=str(index_path))

    if not index_path.is_file():
        report.problems.append("index.html is missing")
        report.status = "FAIL"
        return report

    html = index_path.read_text(encoding="utf-8", errors="replace")
    if not html.strip():
        report.problems.append("index.html is empty")
    if opts.check_localhost_urls and _contains_runtime_localhost(html):
        report.problems.append("index.html contains a localhost URL")

    asset_re = _build_asset_regex(static_url, app.name, static_base)
    script_src_re = _build_script_src_regex(static_url, app.name, static_base)

    app_url_prefix = f"{static_url}{app.name}/"
    app_refs = sorted({_clean_ref(match.group(0)) for match in asset_re.finditer(html)})
    report.refs = len(app_refs)
    entry_refs = [ref for ref in app_refs if ENTRY_RE.search(ref)]
    if not entry_refs:
        report.problems.append("No JS/CSS entry reference found in index.html")

    checked_paths: set[Path] = set()
    for ref in app_refs:
        relative = ref.removeprefix(static_url)
        if not _is_safe_relative_path(relative):
            report.problems.append(f"Path escapes app directory: {ref}")
            continue
        path = (static_root / Path(*relative.split("/"))).resolve()
        if not path.is_relative_to(app_root_resolved):
            report.problems.append(f"Path escapes app directory: {ref}")
            continue
        if not path.is_file():
            report.missing.append(ref)
            continue
        if path.stat().st_size <= 0:
            report.problems.append(f"Empty asset: {ref}")
        checked_paths.add(path)

        if collected_paths is not None:
            fingerprinted = collected_paths.get(relative)
            if not fingerprinted:
                report.problems.append(f"Missing from staticfiles.json: {ref}")
            else:
                normalized_fp = fingerprinted.replace("\\", "/")
                if not _is_safe_relative_path(normalized_fp):
                    report.problems.append(f"Path escapes static root in staticfiles.json: {fingerprinted}")
                else:
                    fp_path = (static_root / Path(*normalized_fp.split("/"))).resolve()
                    if not fp_path.is_relative_to(static_root_resolved) or not fp_path.is_file():
                        report.problems.append(f"staticfiles.json target missing: {static_url}{normalized_fp}")

    if opts.require_hashed_entries:
        for ref in entry_refs:
            filename = PurePosixPath(ref).name
            if not _is_hashed_entry(filename):
                report.problems.append(f"Unhashed entry asset: {ref}")

    pending = [p for p in checked_paths if p.suffix.lower() in TEXT_SCAN_SUFFIXES]
    while pending:
        path = pending.pop()
        text = path.read_text(encoding="utf-8", errors="replace")
        report.checked_files += 1
        rel_label = path.relative_to(static_root_resolved).as_posix()

        if opts.check_localhost_urls and _contains_runtime_localhost(text):
            report.problems.append(f"Localhost URL found: {static_url}{rel_label}")
        if opts.check_inline_source_maps and "sourceMappingURL=data:" in text:
            report.problems.append(f"Inline source map found: {static_url}{rel_label}")

        if opts.check_dynamic_chunks:
            for match in RELATIVE_CHUNK_RE.finditer(text):
                raw_chunk = match.group("path")
                if "${" in raw_chunk:
                    continue
                chunk = (path.parent / raw_chunk).resolve()
                if not chunk.is_relative_to(app_root_resolved):
                    report.problems.append(f"Dynamic chunk escapes app directory: {raw_chunk}")
                    continue
                if not chunk.is_file():
                    chunk_rel = chunk.relative_to(static_root_resolved).as_posix()
                    report.missing.append(f"{static_url}{chunk_rel}")
                elif chunk not in checked_paths:
                    checked_paths.add(chunk)
                    if chunk.suffix.lower() in TEXT_SCAN_SUFFIXES:
                        pending.append(chunk)

    _check_manifest(
        app=app,
        app_root=app_root,
        html=html,
        static_url=static_url,
        script_src_re=script_src_re,
        missing=report.missing,
        problems=report.problems,
    )

    # Deduplicate and sort for deterministic output
    report.missing = sorted(set(report.missing))
    report.problems = sorted(set(report.problems))
    report.status = "OK" if not report.missing and not report.problems else "FAIL"
    return report


def verify_apps(
    static_root: Path,
    apps: Sequence[AppSpec],
    options: GuardOptions | None = None,
) -> VerificationReport:
    """Verify all configured Vite apps under ``static_root``."""
    opts = options or GuardOptions()
    result = VerificationReport()

    collected_paths: Mapping[str, str] | None = None
    if opts.check_collected_manifest:
        collected_paths = _load_collected_manifest(static_root, result.failures)

    for app in apps:
        app_report = verify_app(
            static_root=static_root,
            app=app,
            options=opts,
            collected_paths=collected_paths,
        )
        result.apps[app.name] = app_report
        for item in app_report.missing:
            result.failures.append(f"{app.name}: missing {item}")
        for item in app_report.problems:
            result.failures.append(f"{app.name}: {item}")

    return result
