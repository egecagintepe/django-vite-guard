<p align="center">
  <img src="assets/banner.svg" alt="django-vite-guard banner" width="100%" />
</p>

<p align="center">
  <strong>Fail deploys on broken Vite builds — not on users' screens.</strong><br/>
  Pure-Python verifier + Django management command for collected Vite frontend assets.
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.12.10-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.12.10" />
  <img src="https://img.shields.io/badge/Django-6.1.4-092E20?style=flat-square&logo=django&logoColor=white" alt="Django 6.1.4" />
  <img src="https://img.shields.io/badge/Vite-6.4.6-646CFF?style=flat-square&logo=vite&logoColor=white" alt="Vite 6.4.6" />
  <img src="https://img.shields.io/badge/Core_Deps-0-10B981?style=flat-square" alt="Zero core dependencies" />
  <img src="https://img.shields.io/badge/License-MIT-F59E0B?style=flat-square" alt="MIT License" />
</p>

<p align="center">
  <a href="#how-it-works">How it works</a> •
  <a href="#installation">Installation</a> •
  <a href="#configuration">Configuration</a> •
  <a href="#checks-performed">Checks</a> •
  <a href="#usage">Usage</a> •
  <a href="#ci-usage">CI</a> •
  <a href="#limitations">Limitations</a>
</p>

---

## Why this exists

In Django projects serving one or more Vite-built SPAs, a backend deploy can succeed while the browser renders a blank white screen:

- `index.html` references hashed assets that were never collected or are missing on disk.
- `index.html` entry hashes drift out of sync with the Vite manifest.
- A lazy-loaded dynamic import (`import("./chunk-XYZ.js")` or `` import(`./chunk-XYZ.js`) ``) points to a missing file.
- An asset file exists on disk but is empty (`0` bytes).
- A development artifact slips into production (`http://localhost:...`, `http://127.0.0.1:...`, or inline `sourceMappingURL=data:` maps).
- An unhashed entry breaks browser caching.
- A relative path in HTML, JS, or a manifest escapes the app directory.

`django-vite-guard` inspects the final deployable directory under `STATIC_ROOT` and returns a non-zero exit code if any check fails.

---

## How it works

<p align="center">
  <img src="assets/pipeline.svg" alt="django-vite-guard verification pipeline" width="100%" />
</p>

---

## `django-vite` vs `django-vite-guard`

<table>
  <tr>
    <th width="50%"><code>django-vite</code></th>
    <th width="50%"><code>django-vite-guard</code></th>
  </tr>
  <tr>
    <td><strong>Loads</strong> Vite assets in Django templates.</td>
    <td><strong>Verifies</strong> built and collected assets after <code>vite build</code> + <code>collectstatic</code>.</td>
  </tr>
  <tr>
    <td>Injects <code>&lt;script&gt;</code> / <code>&lt;link&gt;</code> tags and supports the dev server.</td>
    <td>Checks disk integrity, manifests, chunks, hashes, dev leaks, and path safety.</td>
  </tr>
  <tr>
    <td>Runtime template integration.</td>
    <td>Deploy-time / CI gate (zero core dependencies).</td>
  </tr>
</table>

---

## Tested environment

Only the following versions have been tested:

| Component | Tested Version |
| :--- | :--- |
| Python | `3.12.10` |
| Django | `6.1.4` |
| Vite | `6.4.6` |

Other versions of Python, Django, or Vite have not been tested yet.

---

## Installation

This package is not published on PyPI. Install directly from GitHub:

```bash
pip install "django-vite-guard[django] @ git+https://github.com/egecagintepe/django-vite-guard"
```

> **Note:** The command above works without credentials once the repository is public. While the repository is private, install from a local checkout or authenticate Git with a token/SSH key:
> ```bash
> pip install -e ".[dev]"
> ```

The core checker has **zero runtime dependencies**. Omit `[django]` if you only need the pure-Python API.

---

## Configuration

Add `django_vite_guard` to `INSTALLED_APPS` and configure `DJANGO_VITE_GUARD` in `settings.py`:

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
}
```

<details>
<summary><strong>All optional settings (defaults shown)</strong></summary>

```python
DJANGO_VITE_GUARD = {
    "APPS": [
        {
            "name": "web",
            "manifest": BASE_DIR / "frontend" / "dist" / ".vite" / "manifest.json",
            # "index": BASE_DIR / "custom" / "index.html",
            # "require_manifest": True,
        },
    ],
    "STATIC_URL": settings.STATIC_URL,       # Supports root-relative or full CDN URLs
    "STATIC_ROOT": settings.STATIC_ROOT,
    "CHECK_COLLECTED_MANIFEST": True,        # Validates staticfiles.json when present
    "REQUIRE_HASHED_ENTRIES": True,
    "CHECK_LOCALHOST_URLS": True,
    "CHECK_INLINE_SOURCE_MAPS": True,
    "CHECK_DYNAMIC_CHUNKS": True,
}
```

</details>

---

## Checks performed

| # | Check | What it catches |
| :-: | :--- | :--- |
| 1 | **Index presence** | Missing or empty `index.html` |
| 2 | **Entry reference** | No JS/CSS entry under `<STATIC_URL><app>/` |
| 3 | **Asset integrity** | Missing or 0-byte assets referenced by HTML or manifest |
| 4 | **`staticfiles.json`** | Missing mapping or broken target when collected manifest exists |
| 5 | **Vite manifest** | Missing/invalid JSON, entry hash mismatch, or missing `file` / `css` / `assets` |
| 6 | **Dynamic chunks** | Missing relative `./...` imports (`.js`, `.mjs`, `.css`, `.wasm`) in quotes or plain backticks |
| 7 | **Entry hashing** | Unhashed entries and plain lowercase word suffixes (e.g. `main-application.js`) |
| 8 | **Localhost leaks** | `http(s)://localhost` / `127.0.0.1` outside known inert library fallbacks |
| 9 | **Inline source maps** | `sourceMappingURL=data:` inside scanned `.js`, `.mjs`, or `.css` files |
| 10 | **Path traversal** | Absolute paths, `..`, `\`, or chunks resolving outside the app directory |

---

## Usage

### Django management command

Run after `vite build` and `collectstatic --noinput`:

```bash
python manage.py vite_guard
```

Machine-readable JSON output (still prints valid JSON and exits `1` on failure):

```bash
python manage.py vite_guard --json
```

Override `STATIC_ROOT` for a single run:

```bash
python manage.py vite_guard --static-root /path/to/collected
```

### Actual output

Tested against a real **Vite 6.4.6** build collected by **Django 6.1.4**:

```text
web: OK (2 refs, 2 files checked)
Frontend asset integrity: OK
```

When a referenced CSS file is removed from `STATIC_ROOT`:

```text
web: FAIL (2 refs, 1 files checked)
  - missing: /static/web/assets/index-DL65rIRg.css
CommandError: Frontend asset verification failed (1 issue(s)).
```

<details>
<summary><strong>Actual <code>--json</code> output</strong></summary>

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

</details>

### Pure-Python API (without Django)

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

---

## CI usage

```yaml
- name: Collect static files
  run: python manage.py collectstatic --noinput

- name: Verify frontend build integrity
  run: python manage.py vite_guard
```

---

## Limitations

- Dynamic chunk scanning uses a regular expression for literal relative paths (`"./..."`, `'./...'`, and plain backtick `` `./...` ``); template literals containing `${...}` and computed or concatenated import paths are not evaluated.
- Hash detection is heuristic: it rejects plain lowercase word suffixes (such as `main-application.js`), but cannot definitively distinguish an all-lowercase alphabetical bundler hash from a word, or a human-readable word containing digits or mixed casing (such as `app-v2core.js` or `app-MyModule.js`) from a real hash.
- Localhost detection relies on a short allowlist of inert library strings (`createHref`, `WorkerGlobalScope`, `No window.location.(origin|href) available to create URL`), so unusual third-party bundles could produce false positives or miss obfuscated endpoints.
- Checks filesystem presence and static patterns only; it does not execute JavaScript in a browser or verify CDN/proxy headers.
- Models single-prefix SPA layouts (`<STATIC_ROOT>/<app>/index.html` with `<STATIC_URL><app>/...`) by default.
- Does not validate `ManifestStaticFilesStorage` post-processing beyond checking `staticfiles.json` path mappings when present.

---

## License

MIT — see [LICENSE](LICENSE).
