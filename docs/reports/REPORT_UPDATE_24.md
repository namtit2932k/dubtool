# REPORT_UPDATE_24 — DubTool `1.0.24` (Update 24 — Pass 0 Pre-Translation AI Context & Glossary, Customizable Subtitle Style + Live Preview, and Project Documentation Audit)

## 1. Summary Table

| Area | Status | Key Verification / Evidence |
| --- | --- | --- |
| Pass 0 Pre-Translation AI Context & Glossary (`S3`) | **PASS** | `src/dubtool/llm/auto_brief.py`, `src/dubtool/llm/client.py`, `src/dubtool/stages/s3_translate.py`, `config.yaml`, `src/dubtool/config.py`, `src/dubtool/job.py`, `tests/test_pass0_and_subtitle_style.py`; lightweight 1-call context/glossary extraction on sampled start/middle/end lines (`MIN_UNITS_FOR_AUTO_BRIEF = 8`), cached in `<job_dir>/auto_brief.json` (kept in `_LIGHT_KEEP_FILES`), user brief/glossary always win, CJK values filtered out, fail-safe on non-fatal errors, toggleable via **Settings → General** (`auto_brief`, default `true`) |
| Customizable Subtitle Style + Live Preview (`S7` + GUI) | **PASS** | `src/dubtool/stages/s7_subtitles.py`, `src/dubtool/app/ui/subtitle_style.py`, `src/dubtool/app/ui/settings_dialog.py`, `src/dubtool/app/ui/main_window.py`, `src/dubtool/app/settings.py`, `src/dubtool/api.py`, `src/dubtool/app/i18n/vi.py`, `src/dubtool/app/i18n/en.py`, `tests/test_pass0_and_subtitle_style.py`; WYSIWYG preview (16:9 / 9:16 + bright/dark scenes) with size %, vertical position %, text color, background opacity/color (`0%` Transparent outline `BorderStyle=1` vs box `BorderStyle=3`), outline color, reset button, quick **Customize subtitle style…** button on MainWindow, and S7-only `stage_inputs_hash` invalidation |
| Documentation Audit, Historical Archiving & Sync | **PASS** | Archived 16 historical spec files (`agent/AGENT.md`, `agent/AGENT_UPDATE*.md`) + `docs/PROPOSAL_VIENEU_TTS.md` with clear top warning banners, removed the obsolete duplicate review-notes scratch file under `agent/`, and synced all active living docs (`agent/PROJECT_STATE.md`, `docs/ARCHITECTURE.md`, `docs/WORKSPACE.md`, `README_BUILD.md`, `tests/SKIPS.md`, `packaging/THIRD_PARTY.md`, `README.md`, `docs/README.vi.md`, `src/dubtool/disk_report.py`) |
| Live Windows Desktop E2E Verification (`test_china11.mp4`) | **PASS** | Launched live DubTool GUI via Windows UIA (`agent-desktop`) at 125% DPI, opened **Customize subtitle style…** directly to **Settings → Subtitles**, selected `115%` + `Trong suốt` transparent outline, dubbed `test_china11.mp4` (`00:35`, `1920×1080`, `6/6` units, `0` CJK leaks) in ~30s, verified burned subtitle frames + `.docx` output, verified live Pass 0 (`1.76s`, `0` CJK leaks, accurate Hán-Việt glossary), and polished two 125% DPI UI layout details found live |

---

## 2. Release & Audit Evidence

Run via `scripts/release.py 24`, `scripts/definition_of_done.py --update 24`, and `scripts/verify_release.py --audit`.

Required verification commands (full raw post-release outputs recorded verbatim in `RELEASE_EVIDENCE.txt` and `DOD_REPORT.md`):
```bash
git log -1 --format=%H
git status -sb
git ls-remote origin refs/heads/main
```

Pre-release `scripts/verify_release.py --audit` snapshot (live GitHub API vs local repo):

| Tag | Tag Commit | GitHub Release | Evidence / BUILD_INFO | Status |
| --- | --- | --- | --- | --- |
| `v1.0.23` | `d71df9ca` | Yes | `BUILD_INFO=d71df9ca, sha256=c9da0b80d0c8…` | ok |
| `v1.0.22` | `6ac63198` | Yes | `BUILD_INFO=6ac63198, sha256=b9b37165f261…` | ok |
| `v1.0.21` | `226bc5ec` | Yes | `BUILD_INFO=226bc5ec, sha256=8682b79e053e…` | ok |
| `v1.0.20` | `6355909d` | Yes | `BUILD_INFO=6355909d, sha256=e0b397690a8d…` | ok |
| `v1.0.19` | `e04784a7` | Yes | `BUILD_INFO=e04784a7, sha256=c262fdfe95ff…` | ok |
| `v1.0.18` | `a9c4680a` | Yes | `BUILD_INFO=a9c4680a, sha256=387c4b58777c…` | ok |
| `v1.0.17` | `6bc8192a` | Yes | `BUILD_INFO=6bc8192a, sha256=ed404ad50746…` | ok |
| `v1.0.16` | `76ba8313` | Yes | `BUILD_INFO=76ba8313, sha256=fad95de80966…` | ok |
| `v1.0.15` | `102528cd` | Yes | `BUILD_INFO=102528cd, sha256=ba9990083f37…` | ok |
| `v1.0.14` | `045660d0` | Pre-release | Mismatched tree (`63c85a18` != `045660d0`), superseded by `v1.0.15` | pre-release, superseded |
| `v1.0.13` | `63c85a18` | No | Historical | tag only |
| `v1.0.12`–`v1.0.10` | `04531dd3`–`1f25a1a9` | Yes | Pre-Update-15 release | no evidence |
| `v1.0.9`–`v1.0.6` | `ad373d84`–`1d8c6428` | No | Historical (`v1.0.8` on `262f9ebd`) | tag only |

---

## 3. Detailed Changes in Update 24 (`1.0.24`)

- **Pass 0 — Pre-Translation AI Context & Glossary (`S3`):**
  - Added `src/dubtool/llm/auto_brief.py` (`sample_transcript_lines`, `transcript_fingerprint`, `parse_auto_brief_reply`, `merge_brief_and_glossary`, `run_auto_brief`) and `LLMClient.analyze_context()` in `src/dubtool/llm/client.py`.
  - Wired into `src/dubtool/stages/s3_translate.py` before parallel chunk translation when `translate.auto_brief` is enabled (default `true`) and transcript has `>= 8` units.
  - Caches output to `<job_dir>/auto_brief.json` (preserved in `job._LIGHT_KEEP_FILES`), strips any CJK-leaking glossary values, merges with user brief/glossary so user instructions always win, and degrades gracefully on non-fatal errors.
  - Exposed **Tự phân tích bối cảnh (Pass 0)** / **Auto-analyze context (Pass 0)** checkbox in **Settings → General**.
- **Subtitle Style Customization & Live Preview (`S7` + GUI):**
  - Extended `src/dubtool/stages/s7_subtitles.py` with `normalize_hex_color()`, `hex_to_ass_color()` (ASS `&HAABBGGRR` BGR + inverted alpha, preserving `#000000` @ 78% = `&H38000000`), `style_in_units()` (`size_pct` 50–200%, `vertical_pos_pct` 0–40%, portrait width cap, dynamic line-wrap narrowing above `110%`, custom text/background/outline colors), and `build_burn_filter()` (`BorderStyle=3` box vs `BorderStyle=1` transparent outline).
  - Created `src/dubtool/app/ui/subtitle_style.py` (`SubtitlePreviewWidget`, `_ColorPillButton`, `SubtitleStyleWidget`) embedded in the new **Settings → Subtitles** tab, plus a quick **Tùy chỉnh kiểu phụ đề…** / **Customize subtitle style…** button under **Burn subtitles** in `MainWindow.options` (with `QGroupBox` expand/collapse enabled-state synchronization).
  - Persisted `sub_size_pct`, `sub_vertical_pos_pct`, `sub_text_color`, `sub_bg_color`, `sub_bg_opacity`, `sub_outline_color` in `settings.py` (with full validation) and wired through `api.py` → `config.subtitles` so changing subtitle style invalidates only `s7` in `stage_inputs_hash`.
- **Documentation Audit & Cleanup:**
  - Prepended `[ARCHIVED / HISTORICAL SPEC]` warning banners pointing to current canonical docs (`GEMINI.md`, `AGENTS.md`, `agent/PROJECT_STATE.md`, `docs/ARCHITECTURE.md`) across all 16 historical `agent/AGENT*.md` specs (highlighting permanent revocation of the Update 9 author watermark in `AGENT_UPDATE_9.md`) and `docs/PROPOSAL_VIENEU_TTS.md`.
  - Removed the obsolete duplicate review-notes scratch file under `agent/`.
  - Synced `docs/WORKSPACE.md`, `README_BUILD.md`, `docs/ARCHITECTURE.md`, `tests/SKIPS.md`, `packaging/THIRD_PARTY.md`, `README.md`, `docs/README.vi.md`, `src/dubtool/disk_report.py`, and `agent/PROJECT_STATE.md`; updated `site/` fallback version references to `v1.0.24`.

---

## 4. Verification Summary

- **Live GUI + E2E Test on `test_china11.mp4` (`00:35`, `1920×1080`, Chinese promo):**
  - Operated real desktop GUI via `agent-desktop` UIA at 125% DPI: opened **Settings → Subtitles** via **Tùy chỉnh kiểu phụ đề…**, verified **Pass 0** checked in **Settings → General**, configured `115%` + `Trong suốt` transparent outline, imported `test_china11.mp4`, and completed all 7 stages + `.docx` export in ~30s (`6/6` units, `0` CJK leaks, output `12.09 MB` `.mp4` + `0.04 MB` `.docx`).
  - Visually inspected extracted frames from `test_china11_vi.mp4` confirming exact `115%` transparent-outline subtitle rendering; verified live Pass 0 against the real transcript (`1.76s`, accurate genre/tone/brief and 7-term Hán-Việt glossary with `0` CJK leaks).
  - Caught and fixed two real 125% DPI UI polish issues in `subtitle_style.py` + `i18n` (shortened dashed pill label to `Màu…`/`Color…` and tightened preview height so controls display cleanly).
- **Baseline E2E reference:** preserves Update 17/18 (`test9.mp4`, offline VieNeu-TTS v3, 0% overflow, 0 TTS failures) and Update 19/23 (`test_china04.mp4` / `test_china07.mp4`, long Chinese→Vietnamese runs, 0% overflow, streaming S6 mix).
- **Offline test suite (`pytest tests -m "not packaged" -q --timeout=120 -rs`):** **680 passed, 2 skipped** (`tests/test_cleanup.py`, `tests/test_housekeeping.py` — documented in `tests/SKIPS.md`), **0 failed**, including 11 new tests in `tests/test_pass0_and_subtitle_style.py`.
- **Packaged `DubTool.exe` checks:** `--version`, `--selftest` (15/15 PASS including 4 tabs `Khóa API, Chung, Phụ đề, Nâng cao`), `--layout-check` (0 violations across 25 size×state combinations), `--gui-smoke` (10/10 PASS), `--screenshots` + `tests/test_screenshots.py`.
- **Exact build artifact paths, sizes, SHA-256, and review zip SHA-256:** generated mechanically from clean `git archive HEAD` by `scripts/release.py 24` and recorded in `DOD_REPORT.md` and `RELEASE_EVIDENCE.txt`.
