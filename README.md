# django-vite-guard

Validate collected Vite frontend builds under Django's `STATIC_ROOT` before deploying.

## Problem

In Django projects serving one or more Vite-built SPAs, a deployment can succeed on the backend while rendering a blank white screen in the browser. Common causes:

- `index.html` references hashed assets that were not collected or are missing on disk.
- `index.html` script entry hashes do not match the Vite manifest.
- A lazy-loaded dynamic import (`import("./chunk-XYZ.js")`) points to a missing file.
- An asset file exists but is empty (0 bytes).
- A dev artifact slipped into production output (`http://localhost:...`, `http://127.0.0.1:...`, or inline `sourceMappingURL=data:` maps).
- An unhashed entry file breaks cache busting.
- A relative path in HTML, JS, or a manifest escapes the app directory.

`django-vite-guard` checks the final deployable directory under `STATIC_ROOT` and exits non-zero when any of these conditions occur.

## Difference from `django-vite`

- `django-vite` helps Django **load** Vite assets in templates.
- `django-vite-guard` **verifies** the built and collected static files after `vite build` and `collectstatic`. It does not inject template tags or manage the Vite dev server.

## Tested environment

Only the following versions have been tested:

- Python 3.12.10
- Django 6.1.4
- Vite 6.4.6

Other versions of Python, Django, or Vite have not been tested yet.

## Installation

This package is not published on PyPI. Install directly from GitHub:

```bash
pip install "django-vite-guard[django] @ git+https://github.com/egecagintepe/django-vite-guard"
```

Note: The command above works without credentials once the repository is public. While the repository is private, use a local checkout or authenticate Git with a token/SSH key:

```bash
pip install -e ".[dev]"
```

The core checker has zero runtime dependencies. Omit `[django]` if you only want the pure-Python API.

## Configuration

Add `django_vite_guard` to `INSTALLED_APPS` and define `DJANGO_VITE_GUARD` in `settings.py`:

```python
INSTALLED_APPS = [
    # ...
    "django_vite_guard",
]

DJANGO_VITE_GUARD = {
    "APPS": [
        {
            "name": "web",
            # Accepts either a manifest file or a dist/ directory
            # (checks manifest.json, then .vite/manifest.json).
            "manifest": BASE_DIR / "frontend" / "dist" / ".vite" / "manifest.json",
        },
    ],
    # Optional settings (defaults shown):
    # "STATIC_URL": settings.STATIC_URL,
    # "STATIC_ROOT": settings.STATIC_ROOT,
    # "CHECK_COLLECTED_MANIFEST": True,
    # "REQUIRE_HASHED_ENTRIES": True,
    # "CHECK_LOCALHOST_URLS": True,
    # "CHECK_INLINE_SOURCE_MAPS": True,
    # "CHECK_DYNAMIC_CHUNKS": True,
}
```

## Usage

Run after `vite build` and `python manage.py collectstatic --noinput`:

```bash
python manage.py vite_guard
```

Machine-readable output:

```bash
python manage.py vite_guard --json
```

Override `STATIC_ROOT` for a single run:

```bash
python manage.py vite_guard --static-root /path/to/collected
```

### Actual output

Tested against a real Vite 6.4.6 build collected by Django 6.1.4 (`collectstatic --noinput`):

```text
web: OK (2 refs, 2 files checked)
Frontend asset integrity: OK
```

With `--json`:

```json
{
  "web": {
    "index": "<STATIC_ROOT>/web/index.html",
    "refs": 2,
    "checked_files": 2,
    "missing": [],
    "problems": [],
    "status": "OK"
  }
}
```

When a referenced CSS file is removed from `STATIC_ROOT`:

```text
web: FAIL (2 refs, 1 files checked)
  - missing: /static/web/assets/index-DL65rIRg.css
CommandError: Frontend asset verification failed (1 issue(s)).
```

In `--json` mode, failures still print valid JSON to stdout and exit with status code `1`.

### Pure Python usage (without Django)

```python
from pathlib import Path
from django_vite_guard import AppSpec, GuardOptions, verify_apps

report = verify_apps(
    static_root=Path("staticfiles"),
    apps=[AppSpec(name="web", manifest_path=Path("frontend/dist/.vite/manifest.json"))],
    options=GuardOptions(static_url="/static/"),
)

if not report.ok:
    for failure in report.failures:
        print(failure)
    raise SystemExit(1)
```

## Checks performed

1. **Missing or empty `index.html`**
2. **Missing JS/CSS entry reference** under `<STATIC_URL><app>/`
3. **Missing or empty assets** referenced in `index.html` or the Vite manifest
4. **Collected manifest consistency** when `staticfiles.json` exists in `STATIC_ROOT`
5. **Vite manifest validation**: exists, valid JSON, entry hash matches `<script src=...>` in `index.html`, and all `file`, `css`, and `assets` entries exist and are non-empty
6. **Dynamic chunk reachability**: follows explicit relative `./...` imports in single quotes, double quotes, or plain backticks for `.js`, `.mjs`, `.css`, and `.wasm` files recursively (template literals containing `${...}` are skipped)
7. **Unhashed entry assets**: requires a trailing hash-like token of at least 6 characters after `-` or `.` containing at least one digit or mixed uppercase/lowercase letters (rejects plain lowercase word suffixes like `main-application.js`)
8. **Localhost URLs**: flags `http(s)://localhost` and `http(s)://127.0.0.1` outside a small list of known inert library fallbacks (`createHref`, `WorkerGlobalScope`, `No window.location.(origin|href) available to create URL`)
9. **Inline source maps**: flags `sourceMappingURL=data:` in scanned `.js`, `.mjs`, and `.css` files
10. **Path traversal**: rejects paths that are absolute, contain `..` or `\`, or resolve outside the app directory

## CI usage

```yaml
- name: Collect static files
  run: python manage.py collectstatic --noinput

- name: Verify frontend build integrity
  run: python manage.py vite_guard
```

## Limitations

- Dynamic chunk scanning uses a regular expression for literal relative paths (`"./..."`, `'./...'`, and plain backtick `` `./...` ``); template literals with `${...}` and computed or concatenated import paths are not evaluated.
- Hash detection is heuristic: it rejects plain lowercase word suffixes (such as `main-application.js`), but cannot definitively distinguish an all-lowercase alphabetical bundler hash from a word, or a human-readable word containing digits or mixed casing (such as `app-v2core.js` or `app-MyModule.js`) from a real hash.
- Localhost detection relies on a short allowlist of inert library strings, so unusual third-party bundles could produce false positives or miss obfuscated endpoints.
- It checks filesystem presence and basic patterns only; it does not execute JavaScript in a browser or verify CDN/proxy headers.
- Only single-prefix SPA layouts (`<STATIC_ROOT>/<app>/index.html` with `<STATIC_URL><app>/...`) are modeled by default.
- It does not validate `ManifestStaticFilesStorage` post-processing beyond checking `staticfiles.json` path mappings when present.

## License

MIT
