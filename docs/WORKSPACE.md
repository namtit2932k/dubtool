# DubTool Workspace Reference

Every folder and file that can appear in the **project folder** and in the
**build root**, what creates it, who needs it, how to regenerate it, and
whether deleting it is safe. Written from the code —
`src/dubtool/workspace.py` (build root), `src/dubtool/job.py`
(job folders), `packaging/build_exe.ps1` (build), `src/dubtool/app/paths.py`
(installed-app data). `scripts/disk_report.py` compares real top-level
entries against `DOCUMENTED_ENTRIES` in `src/dubtool/disk_report.py` and
flags anything undocumented.

Generated data lives **outside** the project by default
(`<build root>` = `<project parent>/<project name>_build`, override with
`DUBTOOL_BUILD_ROOT`).

## Project folder

| Entry | Created by | Needed by | Regenerate | Regen time | Safe to delete |
|---|---|---|---|---|---|
| `src/` | developer | build, tests, run-from-source | VCS (`git`) | checkout | no (source) |
| `tests/` | developer | pytest | VCS | checkout | no (source) |
| `scripts/` | developer | build, release, verification, maintenance | VCS | checkout | no (source) |
| `packaging/` | developer | build (`dubtool.spec`, `build_exe.ps1`, `vendor_manifest.json`, `models.yaml`, `requirements-lock.txt`) | VCS | checkout | no (source) |
| `site/` | developer | GitHub Pages landing page (`index.html`, `assets/`) | VCS | checkout | no (public site) |
| `.github/` | developer | GitHub Actions CI (`ci.yml`) & Pages (`pages.yml`) | VCS | checkout | no (CI/CD) |
| `docs/` | developer | architecture, release history, update reports (`docs/reports/`), localized README & screenshots | VCS | checkout | no (docs) |
| `AGENTS.md` | safety rules | coding agents (always-on safety rules) | VCS | checkout | no (safety rules) |
| `GEMINI.md` | workspace rules | coding agents (Vietnamese communication, handoff & product rules) | VCS | checkout | no (workspace rules) |
| `agent/` | developer/agent | `PROJECT_STATE.md` (single source of truth) + archived historical specs (`AGENT*.md`) | VCS | checkout | keep `PROJECT_STATE.md`; old `AGENT*.md` are historical archive |
| `LICENSE` | developer | MIT license text (`Copyright (c) 2026 sickyturtlez`) | VCS | checkout | no (license) |
| `.git/` | `git init` | everything (history) | re-clone | minutes | no |
| `.venv/` | `py -m venv` | local Python dev environment (optional) | `py -m venv .venv` + `pip install -e ".[gui,dev]"` | ~2 min | yes (recreated) |
| `.venv-build/` | legacy builds (Update ≤ 9) | nothing (replaced by `<build root>/venv-build`) | build script | build script | yes |
| `.pytest_cache/` | pytest | nothing | any pytest run | seconds | yes |
| `.freebuff/` | agent harness | harness only | harness-managed | n/a | harness-owned; gitignored |
| `.vscode/` | editor | editor | editor | n/a | yes (settings only) |
| `.env` / `.env.example` | user / developer | CLI + GUI read-only fallback API keys | copy example, insert key | 1 min | `.env` never commit; example is source |
| `.gitignore` | developer | git | VCS | checkout | no (source) |
| `config.yaml` | developer / user | pipeline defaults (mirrors `src/dubtool/config.py`) | VCS | checkout | keep (defaults & user edits) |
| `glossary.json` / `glossary.example.json` | user / developer | Stage 3 translation glossary | copy example | 1 min | example is source; `glossary.json` is user data |
| `pyproject.toml` | developer | pip install, pytest markers, extras (`gui`, `dev`, `tts`, `all`) | VCS | checkout | no (source) |
| `README.md`, `README_BUILD.md` | developer | user & build documentation | VCS | checkout | no (docs) |
| `DOD_REPORT.md`, `RELEASE_EVIDENCE.txt`, `REVIEW_NOTES.md`, `REPORT_UPDATE_*.md` | `scripts/release.py` / `definition_of_done.py` | release audit & handoff evidence (`REVIEW_NOTES.md` gitignored; `REPORT_UPDATE_*.md` moved into `docs/reports/` since v1.0.18) | `scripts/release.py <N>` | per release | regenerate via release script |
| `sample/` | user | local E2E test videos (`sample/input`) | user re-copies | manual | `sample/input` no (user's); `sample/output` yes |
| `jobs/` (source runs) | `Job.create` (`src/dubtool/job.py`) | resume/inspect runs | any dub run | minutes | yes when finished (`jobs.max_total_mb` trims) |
| `models/` | automatic download | Whisper + VieNeu-TTS v3 ONNX cache (`models/hf_cache`) | automatic on next run | ~2–5 min | yes (costs re-download) |
| `review/` | `dubtool review-zip` (`scripts/make_review_zip.py`) | handoff review archive | next review zip | seconds | yes (keep newest) |
| `screenshots/` | build/verification runs | README screenshots | `packaging/build_exe.ps1` | ~1 min | yes (newest synced to `docs/images/`) |
| `vendor/` | legacy fallback location | superseded by `<build root>/vendor` | `python scripts/fetch_vendor.py` | ~30 s | yes (preferred under build root) |
| `dist/`, `build/` | legacy local builds (Update ≤ 9) | nothing (builds now write to `<build root>`) | `packaging/build_exe.ps1` | per build | yes |
| `inventory/`, `inventory.zip*` | old inventory snapshots | nothing | `scripts/disk_report.py` (writes to build root) | minutes | yes |
| `eval/` | `dubtool eval-translation` | quality review | same command | minutes | yes (notes) |
| `build_log*.txt`, `exe_build*.log`, `*.log`, `cleanup.log`, `cleanup_dryrun.txt` | legacy root logs (Update ≤ 9) | nothing (logs now live in `<build root>/logs/`) | next tool run | n/a | yes |

## Build root (`src/dubtool/workspace.py`)

| Entry | Created by | Needed by | Regenerate | Regen time | Safe to delete |
|---|---|---|---|---|---|
| `venv-build/` | `packaging/build_exe.ps1` (recreated when lockfile hash changes) | exe build only | delete → next build recreates | ~5 min | yes |
| `pip-cache/` | build script env | faster builds | re-downloaded automatically | n/a | yes |
| `build/` | PyInstaller work dir | nothing after promotion | any build | per build | yes |
| `dist/DubTool/` + `dist/*.zip` | build script (newest pair kept; `-ZipOnly` drops the folder) | testing, shipping | any build | per build | older pairs yes; newest yes (rebuild) |
| `vendor/` | `python scripts/fetch_vendor.py` (pinned FFmpeg 8.1.2 + Noto Sans) | build packaging & FFmpeg runtime | `python scripts/fetch_vendor.py` | ~30 s | yes (auto-regenerated from `packaging/vendor_manifest.json`) |
| `jobs/` | dub runs from source | resume | run again | minutes | yes when finished |
| `models/` | relocated local model cache | offline ASR / TTS runs | re-downloaded on demand | ~2–5 min | yes (costs re-download) |
| `hf-cache/` | sanitized-verification runs (`HF_HOME`/`HF_HUB_CACHE`) | repeat verifications (no re-download) | automatic on next run | ~2–5 min | yes (costs one re-download) |
| `models-cache/` | `DUBTOOL_MODELS_DIR` override for verification runs | same | re-download | n/a | yes |
| `sample_output/` | headless sample runs | e2e evidence | next run | minutes | yes |
| `screenshots/` | build screenshot step | README images | `-Screenshot` step | ~1 min | yes |
| `inventory/` | `scripts/disk_report.py` output history | trend comparison | rerun | minutes | yes |
| `logs/` | every agent/tool log | debugging, reports | next tool run | n/a | yes (keep the review's cited logs) |
| `tmp/` | sanitized homes and temp files (removed after each run) | verification only | n/a | n/a | yes (the run cleans itself) |

`<build root>` never lives inside the project folder — `workspace.build_root()`
refuses that (`src/dubtool/workspace.py`), keeping the repository clean and small.
