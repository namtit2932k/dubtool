# DubTool Architecture & Contributor Guide

This document summarizes DubTool's runtime architecture, pipeline contracts, LLM resilience design, security boundaries, and testing tiers so contributors (and AI coding agents) can work on the codebase directly without reading archived update specs.

---

## 1. High-Level System Overview

DubTool is a Windows 10/11 desktop application (Python + PySide6-Essentials, Emerald Studio dark UI, packaged with PyInstaller) with a shared headless CLI (`dubtool`). Both the GUI and the CLI execute the exact same pipeline entry point (`dubtool.api.run_dub`). A static bilingual landing page (`site/`) is published via GitHub Pages (`.github/workflows/pages.yml`).

```mermaid
flowchart LR
    GUI["Desktop GUI\n(src/dubtool/app/)"] --> SVC["Worker Thread\n(app/service.py)"]
    CLI["CLI\n(src/dubtool/cli.py)"] --> API["Pipeline API\n(src/dubtool/api.py)"]
    SVC --> API
    API --> JOB["Job State & Resume\n(job.py, workspace.py)"]
    API --> STAGES["Pipeline Stages s1 -> s7\n(src/dubtool/stages/)"]
    STAGES --> ASR["Local ASR\nfaster-whisper (CPU)"]
    STAGES --> LLM["LLM Layer + Pass 0\n(src/dubtool/llm/)"]
    STAGES --> TTS["Local TTS\nVieNeu-TTS v3 ONNX"]
    STAGES --> AV["Streaming Mixer & FFmpeg\n(audio_utils.py, subtitles.py)"]
```

### Module Boundaries

| Layer | Location | Responsibility |
| --- | --- | --- |
| **Shared Pipeline API** | `src/dubtool/api.py`, `config.py`, `job.py`, `workspace.py` | Config loading, stable job IDs, atomic JSON persistence, dependency hashes, cancellation, and stage orchestration |
| **Pipeline Stages** | `src/dubtool/stages/s1..s7` | Seven resumable, hash-tracked stages (`job.STAGE_ORDER`: `s1` extract, `s2` transcribe, `s3` translate + Pass 0 context analysis, `s4` TTS, `s5` fit duration, `s6` streaming mix, `s7` customizable subtitles & mux) |
| **Post-Pipeline Export** | `src/dubtool/stages/s8_export_readable.py` | Post-pipeline readable `.docx`/`.txt` translation export invoked by `api.run_dub` after `s1..s7` complete (not part of `STAGE_ORDER` state tracking) |
| **LLM Abstraction** | `src/dubtool/llm/` | Provider adapters (`auto_rotate`, `gemini`, `groq`, `openai`, `anthropic`, `ollama`), catalog (`packaging/models.yaml`), Pass 0 context/glossary analyzer (`auto_brief.py`), `LLMClient` retry/circuit-breaker/split logic, `KeyPool`, `quota_state`, JSON & CJK-leak validation |
| **Offline TTS** | `src/dubtool/tts/vieneu.py` | Lazy-loaded VieNeu-TTS v3 ONNX (`v3turbo_int8` 48 kHz / `v3nano` 24 kHz), HF cache routing, audio sanity checks, deterministic silence trimming |
| **Media & Subtitles** | `src/dubtool/audio_utils.py`, `subtitles.py`, `stages/s7_subtitles.py`, `punctuate.py`, `dub_units.py` | FFmpeg subprocess wrapper (atomic `.part` outputs), 30s-block `soundfile` + `numpy` streaming mixer (`dub_gain_db: +2.5 dB`, RF64-safe), Whisper timestamp repair, customizable Vietnamese-safe ASS/SRT rendering (`size_pct`, `vertical_pos_pct`, text/background/outline colors, `crf: 21`) |
| **Desktop App (GUI)** | `src/dubtool/app/` | PySide6 Emerald Studio UI (`ui/theme.py`, `ui/main_window.py`, `ui/settings_dialog.py`, `ui/subtitle_style.py`), `i18n/` (`vi.py`, `en.py`), Windows Credential Manager (`secrets.py`), offline voice preview (`voice_preview.py`), diagnostics & redaction (`diagnostics.py`, `failguard.py`), self-checks (`selftest.py`, `layout_check.py`) |
| **Landing Page** | `site/`, `.github/workflows/pages.yml` | Bilingual (EN/VI) static product site deployed automatically to GitHub Pages |

---

## 2. Pipeline Stages & Resume Contract

```mermaid
flowchart TD
    IN["Input Video (never overwritten)"] --> S1["s1: Extract 16kHz mono WAV\n(audio.wav)"]
    S1 --> S2["s2: faster-whisper + VAD + repair\n(transcript.json, words.json)"]
    S2 --> P0["s3 / Pass 0 (optional, default ON):\nSample transcript -> Auto Brief & Glossary\n(auto_brief.json)"]
    P0 --> S3["s3: Sentence-unit Translation + Whole-Unit Completeness\n(translated.json, dub_units.json)"]
    S3 --> S4["s4: Offline VieNeu-TTS v3\n(tts/*.wav)"]
    S4 --> S5["s5: Fit Duration (atempo / shorten)\n(fitted/*.wav, schedule.json)"]
    S5 --> S6["s6: Streaming 30s-Block Mix (+2.5 dB dub) + Limiter\n(mixed audio)"]
    S6 --> S7["s7: Customizable Burn Subtitles + Mux (crf 21)\n(final .mp4, .srt)"]
    S7 --> EXP["Post-Pipeline Export (s8_export_readable.py)\n(side-by-side .docx / .txt)"]
```

> **Note on `STAGE_ORDER`:** `job.STAGE_ORDER` tracks exactly the seven resumable stages `["s1", "s2", "s3", "s4", "s5", "s6", "s7"]`. Pass 0 runs inside Stage 3 before chunk translation (cached in `auto_brief.json`), and readable `.docx`/`.txt` generation (`s8_export_readable.py`) runs as a post-pipeline export step in `api.run_dub` once `s1..s7` finish.

### Key Persistence & Recovery Invariants

1. **Non-destructive input:** Input videos are never modified or overwritten.
2. **Stable job ID (`api._stable_job_id`):** Derived from the input video identity and language/ASR settings — intentionally excludes `provider:model` so switching translation models reuses completed **S1/S2** (Whisper) outputs.
3. **Atomic writes (`job.write_json` & `.part` media outputs):** State/JSON files use temporary file + `os.replace`; Stage 1, 6, and 7 media files write to `.part` first before atomic promotion, and resume verifies target artifacts actually exist on disk.
4. **Dependency-aware resume (`job.stage_inputs_hash`):** Each stage stores a hash of its upstream artifacts and relevant config. Unchanged completed stages are skipped; changing voice/model/brief/subtitle style invalidates only downstream stages (e.g. changing subtitle color/size re-runs only `s7`).
5. **Pass 0 cache (`auto_brief.json`) & chunk checkpoints (`translate_chunks.json`):** Pass 0 analyzes sampled lines (start/middle/end) once per transcript fingerprint when `translate.auto_brief: true` and `>= 8` units exist, merges with user brief/glossary (user entries always take priority), and falls back silently on non-fatal errors. Completed translation chunks persist immediately so cancelling mid-S3 resumes cleanly.
6. **Whole-unit completeness & CJK guard (`s3_translate.py`, `llm/parsing.py`):** In sentence mode, `_completeness_pass` validates and re-translates whole `dub_units` (never sliced segment fragments), enforces `check_no_untranslated_cjk`, and runs `normalize_vietnamese_casing`.
7. **Cancellation (`threading.Event`):** Checked across S2 Whisper collection, S3 Pass 0 & LLM waits/retries, S4 TTS synthesis, S5 shortening, S6 streaming mixer blocks, and FFmpeg subprocesses.

---

## 3. LLM Resilience & Free-Tier Auto-Rotate

- **Default Model (`auto-rotate`):** `AutoRotateProvider` interleaves all saved free-tier **Gemini Flash-Lite** (`gemini-3.5-flash-lite`, `gemini-3.1-flash-lite`, `gemini-flash-lite-latest`) and **Groq** (`qwen/qwen3.8-27b`) keys in a single round-robin pool. Paid providers (`openai`, `anthropic`) are never included.
- **Failure handling:**
  - `503` (model-wide overload): adaptive per-model cooldown (`15s → 30s → 45s`, reset on success) with immediate `0 ms` rotation to another provider/key.
  - `429` (minute TPM/RPM): per-slot cooldown respecting short Groq retry hints; daily quota exhaustion marks that `(key, model)` dead for the day (persisted by key fingerprint in `quota_state.py`).
  - `401`/`403`: permanently disables all slots for the invalid key.
  - Truncated JSON / `MAX_TOKENS` (`RequestTooLargeError`): Groq length limits hand off to a ready Gemini slot (8,000-token cap); otherwise `LLMClient` splits the chunk in two once without tripping overload fallback.
  - Untranslated CJK/Kana/Hangul leakage (`parsing.check_no_untranslated_cjk`): rejected at validation and retried automatically (respecting `"keep original"` glossary entries); targeted `_repair_untranslated_cjk` fixes remaining leaked units without redoing clean lines.

---

## 4. Subtitle Customization & Live Preview

- **Config & Settings:** `subtitles` config and `settings.json` persist `size_pct` (50–200%, default `100`), `vertical_pos_pct` (0–40%, default `5`), `text_color` (`#FFFFFF`), `bg_color` (`#000000`), `bg_opacity` (0–100%, default `78`; `0` switches from `BorderStyle=3` opaque/translucent box to `BorderStyle=1` transparent outline mode), and `outline_color` (`#000000`).
- **Rendering parity:** `s7_subtitles.hex_to_ass_color()` converts `#RRGGBB` + opacity to ASS `&HAABBGGRR` (inverted alpha + BGR byte order); portrait videos clamp font size to `min(width/20 * scale, width/13)` and dynamically narrow line wrapping when `size_pct > 110`.
- **WYSIWYG UI:** `src/dubtool/app/ui/subtitle_style.py` provides `SubtitlePreviewWidget` (16:9 / 9:16 + bright/dark backdrop toggles) and `SubtitleStyleWidget`, embedded in **Settings → Subtitles** and accessible directly via the **"Subtitle style…"** button next to "Burn subtitles" in the main window.

---

## 5. Security & Privacy Boundaries

- **Local-only media:** Video decoding, audio extraction, Whisper ASR, VieNeu-TTS synthesis, streaming audio mixing, and subtitle rendering execute locally on the user's machine.
- **Cloud scope:** Only recognized source-language transcript text (plus optional user-provided brief/glossary; and a small sampled excerpt when Pass 0 auto-brief is enabled) is sent to the selected translation provider.
- **Key storage:** Desktop API keys live in **Windows Credential Manager** (`dubtool.app.secrets`); CLI supports read-only `.env` fallback. Keys are never written to `settings.json`, job files, or logs, and are masked/redacted across logger, UI panels, clipboard, and diagnostics exports (`tests/test_no_leak.py`, `scripts/preflight_gates.py`).
- **Safe deletion:** `workspace.safe_rmtree_sanitized()` and `workspace.assert_not_protected_dir()` guard all cleanup/housekeeping routines against protected roots and NTFS junctions/symlinks.

---

## 6. Testing Tiers & Developer Commands

Tests are organized by scope and registered with pytest markers in `pyproject.toml`:

| Tier | Command | What it covers |
| --- | --- | --- |
| **Fast unit / logic** | `python -m pytest tests/test_auto_rotate.py tests/test_groq_provider.py tests/test_s3_optimizations.py tests/test_pass0_and_subtitle_style.py tests/test_dependencies_sync.py -q` | Provider adapters, Pass 0, subtitle style, CJK guard, streaming mixer, dependency sync (~3 s) |
| **Full offline suite (CI)** | `python -m pytest tests --ignore=tests/test_screenshots.py -q --timeout=120 -rs` | 670+ offline unit, integration, security, and PySide6 widget tests (0 API keys) |
| **Static & repo gates** | `python scripts/preflight_gates.py && python scripts/check_readme_links.py` | Secret leak scan, file size / forbidden path checks, README link integrity |
| **GUI & runtime checks** | `python -m dubtool.app.main --selftest && python -m dubtool.app.main --layout-check && python -m dubtool.app.main --gui-smoke` | FFmpeg/Qt/VieNeu check, 25 size×state overflow checks, isolated real-widget E2E smoke |
| **Packaged release** | `python scripts/release.py <N>` | Clean `git archive` build, `.exe` verification, screenshots, 9-rule DoD, GitHub release & `verify_release.py --audit` |

### Debugging a Single Stage

```bash
dubtool status <job_id>            # inspect stage status and hashes
dubtool stage <job_id> s3 --force  # re-run only translation (and Pass 0) on an existing job
dubtool stage <job_id> s7 --force  # re-render subtitles & mux without redoing TTS/mix
dubtool retts <job_id> --ids 5,12  # re-synthesize specific segments
```
