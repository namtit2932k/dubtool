"""settings.json in %APPDATA%/DubTool — never contains secrets (AGU4 8)."""

from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path

from dubtool.app import paths

FILENAME = "settings.json"

DEFAULTS: dict = {
    "language": "vi",            # vi | en
    "model_id": "auto-rotate",
    "fallback_model": "gemini-3.1-flash-lite",
    "overload_policy": "fallback_fast",
    "known_models": [],
    "whisper_model": "small",
    "whisper_device": "auto",    # auto | cpu | cuda
    "burn_subtitles": True,
    "save_srt": False,
    "original_gain_db": -14.0,
    "voice": "Trúc Ly",
    "tts_model": "v3turbo_int8",  # v3turbo_int8 | v3nano (VieNeu-TTS v3 ONNX offline)
    "keep_level": "light",       # none | light | full (AGU10 5.2)
    "default_output_dir": "",
    "jobs_dir": "",              # empty = app default
    "privacy_acknowledged": False,
    "export_readable": True,     # AGU7 task 4: write <name>_vi_translation next to the video
    "readable_format": "docx",   # docx | txt
    "cpu_usage": "balanced",     # low | balanced | maximum (AGU6 4.2)
    "video_encode_preset": "veryfast",  # veryfast | faster | medium (AGU6 4.2)
    "jobs_max_days": 14,         # prune old job folders after N days (AGU6 6.7)
    "jobs_max_total_mb": 3000,   # AGU10 5.3: trim the jobs folder below this
    "translate_priority": "balanced",  # balanced | faithful | timing (AGU8 6.3)
    "auto_brief": True,                # Pass 0: 1-call context & glossary analysis before S3
    "asr_punctuation_prompt": False,   # AGU9 10.4: optional punctuation initial_prompt
    "sub_size_pct": 100,               # 50..200 (%)
    "sub_vertical_pos_pct": 5,         # 0..40 (% from bottom edge)
    "sub_text_color": "#FFFFFF",       # #RRGGBB
    "sub_bg_color": "#000000",         # #RRGGBB
    "sub_bg_opacity": 78,              # 0 (transparent) .. 100 (solid)
    "sub_outline_color": "#000000",    # #RRGGBB
    "settings_schema": 2,
}


def path() -> Path:
    return paths.settings_dir() / FILENAME


def load(raw_path: Path | None = None) -> dict:
    p = raw_path or path()
    data: dict = {}
    if p.exists():
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
    merged = dict(DEFAULTS)
    merged.update({k: v for k, v in (data or {}).items() if v is not None or k in ("privacy_acknowledged",)})
    # AGU13 2.3: Settings migration: a saved last_mode or mode_models is
    # ignored; the model becomes the default gemini-3.5-flash-lite.
    if "last_mode" in (data or {}) or "mode_models" in (data or {}):
        import logging
        logging.getLogger("dubtool").info("migrating legacy modes settings: resetting model to default auto-rotate")
        merged["model_id"] = "auto-rotate"
    merged.pop("last_mode", None)
    merged.pop("mode_models", None)
    # AGU8 task 7.3: one key for the output folder. Migrate the old
    # `default_output` value to `default_output_dir` on load.
    legacy_out = str(data.get("default_output") or "").strip()
    if legacy_out and not str(merged.get("default_output_dir") or "").strip():
        merged["default_output_dir"] = legacy_out
    merged.pop("default_output", None)  # the old key is never written back
    # AGU10 5.2: migrate the old intermediates boolean into keep_level.
    # Only apply when legacy `keep_intermediate` was actually present — a fresh
    # install (`data == {}`) must keep the default `DEFAULTS["keep_level"]`.
    if "keep_level" not in (data or {}) and "keep_intermediate" in (data or {}):
        legacy_keep = bool(data.get("keep_intermediate"))
        merged["keep_level"] = "light" if legacy_keep else "none"
    merged.pop("keep_intermediate", None)  # the old key is never written back
    # One-time migration from pre-v1.0.19 settings: move legacy congested
    # default fallback models (gemini-3.6-flash / gemini-3.8-flash) to the
    # fast, reliable gemini-3.1-flash-lite. Explicit user picks saved under
    # settings_schema >= 2 are preserved.
    if data and int(data.get("settings_schema") or 0) < 2:
        if str(merged.get("fallback_model") or "").strip() in (
            "gemini-3.6-flash",
            "gemini-3.8-flash",
        ):
            import logging

            logging.getLogger("dubtool").info(
                "migrating legacy fallback_model %r -> 'gemini-3.1-flash-lite'",
                merged.get("fallback_model"),
            )
            merged["fallback_model"] = "gemini-3.1-flash-lite"
    merged["settings_schema"] = 2
    # Migrate legacy edge-tts voice & backup voice keys to VieNeu-TTS v3.
    from dubtool.tts.vieneu import normalize_mode, resolve_voice

    merged["tts_model"] = normalize_mode(merged.get("tts_model"))
    merged["voice"] = resolve_voice(merged.get("voice"), merged["tts_model"])
    merged.pop("tts_backup_voice", None)
    return merged


def save(settings: dict, raw_path: Path | None = None) -> None:
    """Atomic write; caller must ensure the dict has no secrets."""
    p = raw_path or path()
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(p.parent), suffix=".tmp")
    tmp_path = Path(tmp)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(settings, f, ensure_ascii=False, indent=2)
        os.replace(str(tmp_path), str(p))
    finally:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


def validate(settings: dict) -> list[str]:
    """Return a list of human-readable problems; empty when valid."""
    problems: list[str] = []
    lang = str(settings.get("language", ""))
    if lang not in ("vi", "en"):
        problems.append("language must be 'vi' or 'en'")
    if str(settings.get("whisper_model", "")) not in ("tiny", "base", "small", "medium", "large-v3"):
        problems.append("whisper_model must be tiny|base|small|medium|large-v3")
    if str(settings.get("whisper_device", "")) not in ("auto", "cpu", "cuda"):
        problems.append("whisper_device must be auto|cpu|cuda")
    gain = settings.get("original_gain_db")
    if not isinstance(gain, (int, float)) or not (-24 <= float(gain) <= -6):
        problems.append("original_gain_db must be between -24 and -6 dB")
    tts_model = str(settings.get("tts_model", "v3turbo_int8"))
    if tts_model not in ("v3turbo_int8", "v3nano"):
        problems.append("tts_model must be 'v3turbo_int8' or 'v3nano'")
    from dubtool.tts.vieneu import migrate_voice, valid_voice_ids

    voice = migrate_voice(str(settings.get("voice", "")))
    if voice not in valid_voice_ids(tts_model if tts_model in ("v3turbo_int8", "v3nano") else "v3turbo_int8"):
        problems.append("voice must be a valid VieNeu-TTS Vietnamese preset voice")
    if str(settings.get("cpu_usage", "")).lower() not in ("low", "balanced", "maximum"):
        problems.append("cpu_usage must be low|balanced|maximum")
    if str(settings.get("readable_format", "docx")).lower() not in ("docx", "txt"):
        problems.append("readable_format must be docx|txt")
    if str(settings.get("video_encode_preset", "")).lower() not in ("veryfast", "faster", "medium"):
        problems.append("video_encode_preset must be veryfast|faster|medium")
    if str(settings.get("translate_priority", "balanced")).lower() not in ("balanced", "faithful", "timing"):
        problems.append("translate_priority must be balanced|faithful|timing")
    if not isinstance(settings.get("auto_brief", True), bool):
        problems.append("auto_brief must be true or false")
    if not isinstance(settings.get("asr_punctuation_prompt"), bool):
        problems.append("asr_punctuation_prompt must be true or false")
    sub_size = settings.get("sub_size_pct", 100)
    if not isinstance(sub_size, (int, float)) or not (50 <= float(sub_size) <= 200):
        problems.append("sub_size_pct must be between 50 and 200")
    sub_vpos = settings.get("sub_vertical_pos_pct", 5)
    if not isinstance(sub_vpos, (int, float)) or not (0 <= float(sub_vpos) <= 40):
        problems.append("sub_vertical_pos_pct must be between 0 and 40")
    sub_bg_op = settings.get("sub_bg_opacity", 78)
    if not isinstance(sub_bg_op, (int, float)) or not (0 <= float(sub_bg_op) <= 100):
        problems.append("sub_bg_opacity must be between 0 and 100")
    for color_key in ("sub_text_color", "sub_bg_color", "sub_outline_color"):
        cval = str(settings.get(color_key, "") or "").strip()
        if not re.fullmatch(r"#[0-9A-Fa-f]{6}", cval):
            problems.append(f"{color_key} must be a #RRGGBB hex color")
    days = settings.get("jobs_max_days", 14)
    if not isinstance(days, int) or not (1 <= days <= 365):
        problems.append("jobs_max_days must be an integer between 1 and 365")
    model_id = str(settings.get("model_id") or "").strip()
    if model_id and not re.fullmatch(r"[A-Za-z0-9._/\-]{1,128}", model_id):
        problems.append(
            f"model_id has characters outside A-Z a-z 0-9 . _ - /: {model_id[:40]}"
        )
    jobs_dir_raw = str(settings.get("jobs_dir") or "").strip()
    if jobs_dir_raw:
        from dubtool import workspace

        try:
            workspace.assert_not_protected_dir(Path(jobs_dir_raw), action="jobs_dir")
        except Exception as exc:
            problems.append(f"jobs_dir points to a protected directory: {exc}")
    return problems
