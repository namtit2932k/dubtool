"""`run_dub` — the library entry point the desktop app uses (AGU4 6.3).

The pipeline stages (s1–s7) are the exact code the CLI has always used; this
module adds mode resolution, cancellation between items/stages, progress
events parsed from the stage logs, a stable job id for resume, and atomic
output delivery. The CLI keeps its own path (same stage code, same behavior).

Cancellation is cooperative: stages s3/s4/s5 accept a `cancel` event and
raise `StageCancelled` between items; every other stage is checked between
stages. On cancel the job is left resumable (stage stays non-'done').
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Protocol

from dubtool import config as config_mod
from dubtool.job import STAGE_ORDER, StageCancelled


class SecretsProvider(Protocol):
    def get_keys(self, provider: str = "gemini") -> list[str]: ...


@dataclass
class DubOptions:
    model: str = "gemini-3.5-flash-lite"  # catalog model id (any provider)
    provider: str | None = None            # forced provider when ambiguous
    burn_subtitles: bool = True
    save_srt: bool = False
    original_gain_db: float = -14.0
    voice: str = "Trúc Ly"
    tts_mode: str = "v3turbo_int8"
    video_language: str = "auto"
    keep_level: str = "light"          # none | light | full (AGU10 5.2)
    description: str | None = None     # video brief text (user-supplied)
    translate_concurrency: int | None = None
    output_name_base: str | None = None
    whisper_model: str | None = None
    whisper_device: str | None = None
    # AGENT_UPDATE_7.md task 4: the customer-readable translation file.
    export_readable: bool = True
    readable_format: str = "docx"      # docx | txt
    subtitles_only: bool = False       # stop after ASR and export .srt + transcript only
    mode: str | None = None

    def __post_init__(self) -> None:
        if self.mode:
            if self.mode == "accurate":
                self.model = "gemini-3.8-flash"
            elif self.mode == "fast":
                self.model = "gemini-3.5-flash-lite"


@dataclass
class ProgressEvent:
    stage: str
    state: str                          # start|progress|done|error|skipped
    done: int | None = None
    total: int | None = None
    message: str | None = None
    elapsed_s: float | None = None


@dataclass
class DubResult:
    ok: bool = False
    code: str = "ok"    # ok|cancelled|output_exists|invalid|error
    cancelled: bool = False
    out_video: Path | None = None
    out_srt: Path | None = None
    out_readable: Path | None = None   # <name>_vi_translation.docx|.txt (AGU7 task 4)
    job_id: str | None = None
    job_dir: Path | None = None
    source_language: dict | None = None
    readable_warning: str | None = None  # set when the video is ok but the export failed
    error: str | None = None
    detail: str | None = None
    llm_requests: int | None = None                     # AGU6 5.2
    llm_requests_per_stage: dict[str, int] | None = None  # AGU6 5.2


# Log lines the stage modules emit for progress counting:
#   s3: "... chunk 2 done (45/71 units)"  (also "... segments)")
#   s4/s5: "s4: progress 3/50"
_PROGRESS_RE = re.compile(
    r"(?P<stage>s[345]): (?:units )?chunk \d+ done \((?P<chunk_done>\d+)/(?P<n>\d+)"
    r"|progress (?P<done>\d+)/(?P<total>\d+)"
)


class _LogBridge(logging.Handler):
    """Mirrors dubtool log records into the job log file and progress events."""

    def __init__(self, job_log_path: Path, emit: Callable[[ProgressEvent], None], stage: str):
        super().__init__(level=logging.INFO)
        self._file = open(job_log_path, "a", encoding="utf-8")
        self._fmt = logging.Formatter()
        self._emit = emit
        self._stage = stage

    def emit(self, record: logging.LogRecord) -> None:  # noqa: A003
        line = f"{self._fmt.formatTime(record, '%Y-%m-%d %H:%M:%S')} {record.levelname} {record.getMessage()}\n"
        try:
            self._file.write(line)
            self._file.flush()
        except OSError:
            pass
        if record.name != "dubtool":
            return
        m = _PROGRESS_RE.match(record.getMessage())
        if m and m.group("stage") == self._stage:
            if m.group("done"):
                done, total = int(m.group("done")), int(m.group("total"))
            else:
                done, total = int(m.group("chunk_done")), int(m.group("n"))
            self._emit(ProgressEvent(stage=self._stage, state="progress", done=done, total=total))

    def close(self) -> None:
        try:
            self._file.close()
        except OSError:
            pass
        super().close()


def _stable_job_id(video: Path, options: DubOptions) -> str:
    """Same video (path, size, mtime) + output/voice options -> same job id,
    so switching translation models reuses S1/S2 (Whisper transcript) while
    stage_inputs_hash still invalidates S3/S5 when the LLM model changes."""
    import hashlib

    h = hashlib.sha256()
    for part in (
        str(video.resolve()),
        str(video.stat().st_size),
        str(int(video.stat().st_mtime)),
        "burn" if options.burn_subtitles else "noburn",
        "srt" if options.save_srt else "nosrt",
        f"{options.original_gain_db}",
        options.voice,
        options.tts_mode,
        options.output_name_base or "",
    ):
        h.update(part.encode("utf-8"))
        h.update(b"\x00")
    return h.hexdigest()[:12]


def _classify_error(exc: Exception) -> tuple[str, str | None]:
    """Classify by exception TYPE along the cause chain (AGENT_UPDATE_7.md
    4.3) — the old substring matching put the SDK's "timeout" validation
    error under `network`, telling a user with working internet that the
    network was down. LLM-level wrappers carry the transport verdict inside
    their type when the provider mapped it (TimeoutLLMError etc.)."""
    detail = repr(exc)
    if isinstance(exc, StageCancelled):
        return "cancelled", detail
    from dubtool.llm.base import (
        InternalLLMError,
        InvalidKeyError,
        MissingKeyError,
        NetworkLLMError,
        RateLimitError,
        RateLimitExhausted,
        TimeoutLLMError,
        _is_internal,
        _transport_kind,
        _walk,
    )
    # AGU8 2.4: the dedicated TTS-unavailable error (all retry rounds +
    # optional fallback exhausted, finished clips preserved) is never
    # matched by the generic network branch.
    from dubtool.tts.base import TTSUnavailableError
    for e in _walk(exc):
        if isinstance(e, TTSUnavailableError):
            return "tts_unavailable", detail
    from dubtool.llm.budget import BudgetExhausted
    for e in _walk(exc):
        if isinstance(e, (RateLimitError, RateLimitExhausted, BudgetExhausted)):
            return "quota", detail
    kind = _transport_kind(exc)
    has_timeout = any(isinstance(e, TimeoutLLMError) for e in _walk(exc))
    has_network = any(isinstance(e, NetworkLLMError) for e in _walk(exc))
    if kind == "timeout" and not has_network:
        return "timeout", detail
    if kind == "network" or has_network:
        return "network", detail
    if has_timeout:
        return "timeout", detail
    for e in _walk(exc):
        if isinstance(e, (InvalidKeyError, MissingKeyError)):
            return "invalid_key", detail
    if _is_internal(exc) or isinstance(exc, InternalLLMError):
        return "internal", detail
    # Legacy provider-level codes carried on the exception object (a
    # status/reason check, not a message-text check).
    if _is_model_not_found(exc):
        return "model_not_found", detail
    lowered = str(exc).lower()
    if "resource_exhausted" in lowered:
        return "quota", detail
    if "no space" in lowered or "disk full" in lowered:
        return "disk_full", detail
    if "ffmpeg" in lowered:
        return "ffmpeg_missing", detail
    if "api key" in lowered or "placeholder" in lowered or "missingkey" in detail.lower():
        return "invalid_key", detail
    return "error", detail


def _is_model_not_found(exc: BaseException) -> bool:
    """404 / NOT_FOUND from the provider's error object (never from the
    message text)."""
    from dubtool.llm.base import _walk

    code = getattr(exc, "code", None)
    status = str(getattr(exc, "status", "") or "").upper()
    if code == 404 or status == "NOT_FOUND":
        return True
    return any(
        (getattr(e, "code", None) == 404
         or str(getattr(e, "status", "") or "").upper() == "NOT_FOUND")
        for e in _walk(exc)
    )


def _open_or_create_job(job_id: str, jobs_root: Path, video: Path,
                        copy_input: bool = False) -> "Job":
    from dubtool.job import Job

    source_name = "input" + video.suffix
    job_dir = jobs_root / job_id
    if not job_dir.exists():
        job_dir.mkdir(parents=True, exist_ok=True)
    job = Job(job_dir, source_name)
    job.ensure_dirs()
    if copy_input:
        # Historical copy_into-the-job-dir behavior (config jobs.copy_input:
        # true) — copy only when the stored copy is missing or resized.
        if not job.input_video.exists() or job.input_video.stat().st_size != video.stat().st_size:
            job.copy_input(video)
            job.record_original(video)
    elif "original" not in job.state:
        # Legacy jobs keep using their input.mp4 (or their already recorded
        # original) — never re-record, or a changed file would be silently
        # accepted (AGU10 5.1; validation happens in resolve_input).
        job.record_original(video)
    job.save()
    return job


def _apply_description(job, options: DubOptions) -> None:
    from dubtool.brief import save_brief

    brief = (options.description or "").strip()
    if brief:
        save_brief(job.dir, brief)


def run_dub(
    video: Path,
    output_dir: Path,
    *,
    options: DubOptions,
    secrets: SecretsProvider,
    progress: Callable[[ProgressEvent], None],
    cancel: threading.Event,
    jobs_dir: Path | None = None,
    force: bool = False,
    extra_overrides: dict | None = None,
    interactive: bool = True,
    overload_dialog: Callable[[], str] | None = None,
    fillers_dialog: Callable[[list], dict | None] | None = None,
    tts_budget_dialog: Callable[..., str] | None = None,
    language_dialog: Callable[[list[dict], bool], str | None] | None = None,
) -> DubResult:
    """Run the full pipeline on one video. Never raises; returns a DubResult.

    `interactive` marks an app-driven run (the overload policy may ask the
    user); `overload_dialog` is the AGU8 3.4 callback answering 'wait' or
    'fallback_fast' when Gemini is overloaded, called only when the policy
    is 'ask'. `tts_budget_dialog` is the AGU11 3.4 callback answering
    'wait10', 'fallback' or 'stop' when voice generation exceeds its
    wait budget (called only when tts.budget_policy is 'ask')."""
    from dubtool import heartbeat

    budget: Any = None  # bound below, inside the try (exception paths read it)
    budget_token: object = None
    llm_budget_mod: Any = None
    hb_token: object = None  # heartbeat binding (reset in finally)
    try:
        video, output_dir = Path(video), Path(output_dir)
        if not video.is_file():
            return DubResult(code="invalid", error=f"video not found: {video}")
        if not output_dir.is_dir():
            return DubResult(code="invalid", error=f"output folder not found: {output_dir}")

        # Keys only from the passed SecretsProvider (never .env in the app;
        # the CLI path builds its list from the env itself). They are handed
        # to the pipeline explicitly (AGENT_UPDATE_5.md 2.4): no os.environ,
        # so a deleted key cannot survive in the process environment and no
        # child process inherits a key. Each provider's keys travel with the
        # provider's name (single-provider secrets objects are accepted).
        keys: dict[str, list[str]] = {}
        if secrets is not None:
            from dubtool.app.secrets import normalize_provider

            for pid in ("gemini", "groq", "openai", "anthropic"):
                getter = getattr(secrets, "get_keys", None)
                provider_keys: list[str] = []
                if callable(getter):
                    provider_keys = [k for k in (getter(pid) or []) if k]
                else:
                    legacy = getattr(secrets, "get_gemini_keys", None)
                    legacy_one = getattr(secrets, "get_gemini_key", None)
                    if callable(legacy) and pid == "gemini":
                        provider_keys = [k for k in (legacy() or []) if k]
                    elif callable(legacy_one) and pid == "gemini":
                        one = legacy_one()
                        if one:
                            provider_keys = [one]
                if provider_keys:
                    keys[normalize_provider(pid)] = provider_keys
        # Model -> provider + per-model defaults from the catalog
        # (packaging/models.yaml); the selected model replaces the old
        # fast/accurate modes entirely.
        from dubtool.llm import catalog as catalog_mod

        user_settings = _user_settings()
        selected_model = str(options.model or catalog_mod.DEFAULT_MODEL_ID)
        info = catalog_mod.require(selected_model)
        pid = str(options.provider or info.provider).lower()
        if not any(keys.values()) and not options.subtitles_only and pid != "ollama":
            return DubResult(code="invalid_key", error="no API key (set it in Settings)")
        default_conc = int(info.translate_concurrency)
        if pid == "auto":
            free_key_count = len(keys.get("gemini") or []) + len(keys.get("groq") or [])
            if free_key_count >= 4:
                default_conc = max(default_conc, 3)
        overrides: dict[str, Any] = {
            "llm_provider": pid,
            "llm": {pid: {"model": selected_model}},
            "tts_voice": options.voice,
            "mix": {"original_gain_db": float(options.original_gain_db)},
            "subtitles": {
                "burn": options.burn_subtitles,
                "size_pct": int(user_settings.get("sub_size_pct", 100) or 100),
                "vertical_pos_pct": int(user_settings.get("sub_vertical_pos_pct", 5) if user_settings.get("sub_vertical_pos_pct") is not None else 5),
                "text_color": str(user_settings.get("sub_text_color", "#FFFFFF") or "#FFFFFF"),
                "bg_color": str(user_settings.get("sub_bg_color", "#000000") or "#000000"),
                "bg_opacity": int(user_settings.get("sub_bg_opacity", 78) if user_settings.get("sub_bg_opacity") is not None else 78),
                "bg_box": int(user_settings.get("sub_bg_opacity", 78) if user_settings.get("sub_bg_opacity") is not None else 78) > 0,
                "outline_color": str(user_settings.get("sub_outline_color", "#000000") or "#000000"),
            },
            "translate": {
                "concurrency": int(
                    options.translate_concurrency
                    if options.translate_concurrency is not None
                    else default_conc
                ),
                "auto_brief": bool(user_settings.get("auto_brief", True)),
            },
        }
        # AGU8 6.3: the Settings → General fidelity preset rides inside
        # cfg.translate (so it is hashed into the stage 3/5 inputs too).
        prio = str(user_settings.get("translate_priority", "balanced") or "balanced").lower()
        if prio in ("faithful", "timing"):
            overrides["translate"]["priority"] = prio
        # Offline VieNeu-TTS v3 ONNX mode (v3turbo_int8 | v3nano).
        from dubtool.tts.vieneu import normalize_mode as _norm_tts_mode, resolve_voice as _resolve_tts_voice

        tts_mode = _norm_tts_mode(options.tts_mode or user_settings.get("tts_model"))
        overrides["tts"] = {"mode": tts_mode}
        overrides["tts_voice"] = _resolve_tts_voice(options.voice, tts_mode)
        # AGU9 10.4: optional punctuation hint for stage 2 — present, not
        # decided; the default stays off (Update 8 measured 41.0% -> 52.5%
        # sentence-final segments on test2 with no extra time).
        if bool(user_settings.get("asr_punctuation_prompt", False)):
            overrides.setdefault("asr", {})["initial_prompt"] = (
                "Xin chào viewers, hôm nay chúng ta sẽ cùng tìm hiểu về một chủ đề khá là thú vị. "
                "Cảm ơn mọi người đã theo dõi hết đoạn này, chúc mọi người một ngày tốt lành!"
            )
        overrides.setdefault("asr", {})["language"] = options.video_language
        if options.whisper_model:
            overrides["whisper_model"] = options.whisper_model
        if options.whisper_device:
            overrides["device"] = options.whisper_device
        if extra_overrides:
            for k, v in extra_overrides.items():
                overrides.setdefault(k, {}).update(v) if isinstance(v, dict) else overrides.update({k: v})

        llm_volatility: dict[str, Any] = {
            # The selected model id (request logs and the run summary name
            # it); the per-model request timeout now comes from the catalog.
            "llm_model": selected_model,
            "llm_fallback_model": str(user_settings.get("fallback_model") or ""),
            "llm_interactive": interactive,
            "llm_overload_dialog": overload_dialog,
            # AGU8 task 4: the filler suggestions dialog (called at most once
            # per run, only on fresh runs, only when the run is interactive)
            # and the video identity for per-video choice storage.
            "fillers_dialog": fillers_dialog,
            "fillers_video": video,
            # AGU11: the TTS budget dialog (ask / fallback / stop).
            "tts_budget_dialog": tts_budget_dialog,
        }

        # Config lives next to the shipped files, so behavior is identical
        # from source and frozen; config.yaml must ship in the bundle.
        from dubtool.app.paths import bundle_root

        root = bundle_root()
        cfg = config_mod.load(root, overrides=overrides)

        # AGU6 4.2: CPU limits are speed settings, not output settings — the
        # thread budget rides on a dedicated attribute (never inside
        # cfg.subtitles, which is hashed into the stage-7 resume hash) and
        # the encode preset DOES ride inside subtitles because the preset
        # changes the file.
        from dubtool.app import cpu as cpu_mod

        cfg.encode_threads = cpu_mod.thread_budget()
        # AGU8 task-2 LLM state shared with the stages (per-mode timeout,
        # the interactive flag and the overload dialog callback). Plain
        # attributes: they are run-scoped, never hashed into resume state.
        cfg.llm_model = llm_volatility["llm_model"]
        cfg.llm_fallback_model = llm_volatility["llm_fallback_model"]
        cfg.llm_interactive = llm_volatility["llm_interactive"]
        cfg.llm_overload_dialog = llm_volatility["llm_overload_dialog"]
        cfg.fillers_dialog = llm_volatility["fillers_dialog"]
        cfg.fillers_video = llm_volatility["fillers_video"]
        cfg.tts_budget_dialog = llm_volatility["tts_budget_dialog"]
        cfg.language_dialog = language_dialog if interactive else None
        _saved = _user_settings()
        _preset = str(_saved.get("video_encode_preset", "")) or None
        if _preset in ("veryfast", "faster", "medium"):
            cfg.subtitles["preset"] = _preset

        # One request budget for the whole run (AGU6 5.2), bound so every
        # stage's LLMClient shares the same counter.
        from dubtool.llm import budget as llm_budget

        llm_budget_mod = llm_budget

        if pid == "auto":
            active_key_count = max(
                1, len(keys.get("gemini") or []) + len(keys.get("groq") or [])
            )
        else:
            active_key_count = len(keys.get(pid) or []) or max(
                (len(v) for v in keys.values()), default=1
            )
        budget = llm_budget.from_config(cfg, key_count=active_key_count)
        budget_token = llm_budget.bind(budget)
        # Update 9 task 3.3: bind the heartbeat emitter — while a stage
        # waits (model call outstanding, retry backoff, rate-limit
        # cooldown) the details panel keeps receiving progress lines
        # instead of going quiet.
        stage_now: dict[str, str] = {"stage": "s1"}

        def _hb(kind: str, message: str) -> None:
            if kind == "progress":
                progress(ProgressEvent(
                    stage=stage_now["stage"], state="progress",
                    message=message,
                ))

        hb_token = heartbeat.bind(_hb)
        requests_per_stage: dict[str, int] = {}
        jobs_root = Path(jobs_dir) if jobs_dir else _default_jobs_dir()
        jobs_root.mkdir(parents=True, exist_ok=True)
        job_id = _stable_job_id(video, options)
        # AGU10 5.1: no copy of the input video by default (config
        # jobs.copy_input restores the historical copy).
        job = _open_or_create_job(job_id, jobs_root, video,
                                  copy_input=bool((cfg.jobs or {}).get("copy_input", False)))
        _apply_description(job, options)

        from dubtool.stages import s1_extract_audio, s2_transcribe
        from dubtool.stages import s3_translate, s4_tts, s5_fit_duration, s6_mix, s7_subtitles

        def _run_s2(j, c, force):
            try:
                return s2_transcribe.run(j, c, force=force, cancel=cancel)
            except TypeError as exc:
                if "cancel" in str(exc):
                    return s2_transcribe.run(j, c, force=force)
                raise

        stage_map = {
            "s1": lambda j, c, force: s1_extract_audio.run(j, c, force=force, cancel=cancel),
            "s2": _run_s2,
            "s3": lambda j, c, force: s3_translate.run(j, c, force=force, cancel=cancel, api_keys=keys),
            "s4": lambda j, c, force: s4_tts.run(j, c, force=force, cancel=cancel),
            "s5": lambda j, c, force: s5_fit_duration.run(j, c, force=force, cancel=cancel, api_keys=keys),
            "s6": lambda j, c, force: s6_mix.run(j, c, force=force, cancel=cancel),
            "s7": lambda j, c, force: s7_subtitles.run(j, c, force=force, cancel=cancel),
        }

        def _stage_artifact_present(stage_name: str) -> bool:
            required = {
                "s1": job.audio_path,
                "s2": job.transcript_path,
                "s3": job.translated_path,
                "s6": job.output_nosubs_path,
                "s7": job.output_path,
            }.get(stage_name)
            return required is None or (required.is_file() and required.stat().st_size > 0)

        for stage in STAGE_ORDER:
            if cancel.is_set():
                return DubResult(code="cancelled", cancelled=True, job_id=job.dir.name)
            # Dependency-aware resume (AGENT_UPDATE_5.md task 5.1): a stage
            # whose recorded inputs hash still matches is skipped ONLY when its
            # required output artifact is still present on disk (e.g. after
            # `keep_level="light"` pruned audio.wav / output.mp4, s1/s6/s7 must
            # re-run cleanly instead of crashing downstream with FileNotFoundError).
            from dubtool.job import stage_inputs_hash

            current_hash = stage_inputs_hash(job, cfg, stage)
            if job.is_done(stage, current_hash) and _stage_artifact_present(stage) and not force:
                logging.getLogger("dubtool").info(
                    "%s: done with unchanged inputs, skipping", stage
                )
                progress(ProgressEvent(stage=stage, state="skipped"))
                if stage == "s2":
                    sl = job.state.get("source_language") if isinstance(job.state, dict) else None
                    if options.subtitles_only:
                        from dubtool.stages import s8_export_readable as s8

                        base = options.output_name_base or video.stem
                        srt_p, txt_p = s8.export_subtitles_only(job.dir, output_dir, base)
                        return DubResult(
                            ok=True,
                            code="subtitles_only",
                            out_srt=srt_p,
                            out_readable=txt_p,
                            job_id=job.dir.name,
                            job_dir=job.dir,
                            source_language=sl,
                        )
                    min_conf = float((cfg.asr or {}).get("language_min_confidence", 0.60) or 0.60)
                    if isinstance(sl, dict) and str(sl.get("code") or "").lower() == "vi":
                        prob = float(sl.get("probability") or 0.0)
                        if prob >= min_conf or sl.get("method") == "manual":
                            pct = int(round(prob * 100))
                            msg = f"Video có vẻ đã là tiếng Việt (độ tin cậy {pct}%). Không cần dịch."
                            return DubResult(
                                ok=False,
                                code="source_is_vietnamese",
                                job_id=job.dir.name,
                                job_dir=job.dir,
                                source_language=sl,
                                error=msg,
                            )
                continue
            progress(ProgressEvent(stage=stage, state="start"))
            stage_now["stage"] = stage
            started = time.monotonic()
            stage_requests_before = budget.used  # AGU6 5.2 per-stage accounting
            bridge = _LogBridge(job.log_path, progress, stage)
            logging.getLogger("dubtool").addHandler(bridge)
            try:
                stage_map[stage](job, cfg, force=force)
            except s2_transcribe.VietnameseSourceDetected as exc:
                done_s = round(time.monotonic() - started, 1)
                job.finish_stage(stage, inputs_hash=current_hash, elapsed_s=done_s)
                progress(ProgressEvent(stage=stage, state="done", message=str(exc), elapsed_s=done_s))
                sl = job.state.get("source_language") if isinstance(job.state, dict) else None
                if options.subtitles_only:
                    from dubtool.stages import s8_export_readable as s8

                    base = options.output_name_base or video.stem
                    srt_p, txt_p = s8.export_subtitles_only(job.dir, output_dir, base)
                    return DubResult(
                        ok=True,
                        code="subtitles_only",
                        out_srt=srt_p,
                        out_readable=txt_p,
                        job_id=job.dir.name,
                        job_dir=job.dir,
                        source_language=sl,
                        error=str(exc),
                    )
                return DubResult(
                    ok=False,
                    code="source_is_vietnamese",
                    job_id=job.dir.name,
                    job_dir=job.dir,
                    source_language=sl,
                    error=str(exc),
                )
            except StageCancelled:
                done_s = round(time.monotonic() - started, 1)
                progress(ProgressEvent(stage=stage, state="error", message="cancelled", elapsed_s=done_s))
                # Leave the job resumable: do not mark the stage failed/done.
                return DubResult(code="cancelled", cancelled=True, job_id=job.dir.name)
            except Exception as exc:
                done_s = round(time.monotonic() - started, 1)
                job.finish_stage(stage, status="failed", error=str(exc), elapsed_s=done_s)
                code, detail = _classify_error(exc)
                progress(ProgressEvent(stage=stage, state="error", message=str(exc), elapsed_s=done_s))
                return DubResult(
                    code=code, cancelled=False, job_id=job.dir.name,
                    error=str(exc), detail=detail,
                )
            finally:
                logging.getLogger("dubtool").removeHandler(bridge)
                bridge.close()
            stage_requests = budget.used - stage_requests_before
            if stage_requests:
                requests_per_stage[stage] = stage_requests
                logging.getLogger("dubtool").info(
                    "%s: %d LLM request(s) used (run total %d/%d)",
                    stage, stage_requests, budget.used, budget.limit,
                )
            stage_elapsed = round(time.monotonic() - started, 1)
            if stage == "s2":
                # AGU8 task 7: real stage-2 time for the whisper-model
                # tooltip in Settings (model, elapsed, video length).
                from dubtool.app import asr_stats

                try:
                    from dubtool import audio_utils as _au

                    _au.MediaCache(job.dir)
                    asr_stats.save({
                        "model": cfg.whisper_model,
                        "s2_elapsed_s": stage_elapsed,
                        "video_s": _au.probe_duration(job.resolve_input()),
                    })
                except Exception:
                    pass
            job.finish_stage(stage, inputs_hash=current_hash, elapsed_s=stage_elapsed)
            progress(
                ProgressEvent(stage=stage, state="done", elapsed_s=stage_elapsed)
            )
            if stage == "s2" and options.subtitles_only:
                from dubtool.stages import s8_export_readable as s8

                base = options.output_name_base or video.stem
                srt_p, txt_p = s8.export_subtitles_only(job.dir, output_dir, base)
                sl = job.state.get("source_language") if isinstance(job.state, dict) else None
                return DubResult(
                    ok=True,
                    code="subtitles_only",
                    out_srt=srt_p,
                    out_readable=txt_p,
                    job_id=job.dir.name,
                    job_dir=job.dir,
                    source_language=sl,
                )

        # Deliver the outputs atomically; never overwrite silently (AGU4 6.3).
        base_name = (options.output_name_base or video.stem) + "_vi.mp4"
        target = output_dir / base_name
        if target.exists() and not force:
            return DubResult(
                code="output_exists", out_video=target, job_id=job.dir.name,
                error=str(target),
            )
        output_dir.mkdir(parents=True, exist_ok=True)
        tmp = output_dir / (base_name + ".part")
        shutil.copyfile(job.output_path, tmp)
        os.replace(tmp, target)

        # AGENT_UPDATE_7.md task 4: the readable translation file. It runs
        # after stage 7 and BEFORE the job folder is cleaned up below (the
        # stage reads only translated.json / units.json / schedule.json),
        # and it is failure-isolated: an export problem never un-dones the
        # video result. If the Word export fails the .txt fallback runs
        # automatically; only failing twice leaves the run readable-less.
        out_readable: Path | None = None
        readable_warning: str | None = None
        if options.export_readable:
            from dubtool.stages import s8_export_readable as s8

            lang = str(_user_settings().get("language") or "vi")
            fmt = "docx" if str(options.readable_format or "docx").lower() == "docx" else "txt"
            duration_s: float | None = None
            try:
                from dubtool import audio_utils

                duration_s = audio_utils.probe_duration(target)
            except Exception:
                duration_s = None  # header row is simply left out
            try:
                out_readable = s8.deliver(
                    job.dir, target, fmt=fmt, lang=lang, duration_s=duration_s,
                    mark_uncertain=bool((cfg.readable or {}).get("mark_uncertain")),
                )
            except Exception as exc:
                logging.getLogger("dubtool").warning(
                    "s8: %s export failed (%s) — trying the .txt fallback", fmt, exc
                )
                try:
                    out_readable = s8.deliver(
                        job.dir, target, fmt="txt", lang=lang, duration_s=duration_s,
                        mark_uncertain=bool((cfg.readable or {}).get("mark_uncertain")),
                    )
                except Exception as exc2:
                    logging.getLogger("dubtool").warning(
                        "s8: readable translation could not be created: %s", exc2
                    )
                    readable_warning = str(exc2)

        out_srt = None
        if options.save_srt and job.srt_path.exists():
            srt_stem = options.output_name_base or video.stem
            srt_target = output_dir / (srt_stem + "_vi.srt")
            tmp_srt = output_dir / (srt_stem + "_vi.srt.part")
            shutil.copyfile(job.srt_path, tmp_srt)
            os.replace(tmp_srt, srt_target)
            out_srt = srt_target

        keep_level = str(getattr(options, "keep_level", "light") or "light").lower()
        if keep_level == "none":
            # Keep only the log (AGU4 7.4): delete everything else (do NOT
            # re-create state.json via job.save() afterwards).
            from dubtool.job import prune_none

            prune_none(job.dir)
        elif keep_level == "light":
            # AGU10 5.2: 'Giữ bản dịch và nhật ký': keep the small
            # translation files and logs, delete the bulky ones.
            from dubtool.job import prune_light

            prune_light(job.dir)
            job.save()
        else:
            job.save()
        sl = job.state.get("source_language") if isinstance(job.state, dict) else None
        result = DubResult(
            ok=True, code="ok", out_video=target, out_srt=out_srt, job_id=job_id,
            job_dir=job.dir,
            source_language=sl,
            llm_requests=budget.used,
            llm_requests_per_stage=requests_per_stage,
        )
        result.out_readable = out_readable
        if readable_warning:
            result.readable_warning = readable_warning
        return result
    except StageCancelled:
        return DubResult(code="cancelled", cancelled=True,
                         llm_requests=getattr(budget, "used", 0))
    except Exception as exc:
        return DubResult(
            code="error", error=str(exc), detail=repr(exc),
            llm_requests=getattr(budget, "used", 0),
        )
    finally:
        heartbeat.reset(hb_token)
        if budget_token is not None and llm_budget_mod is not None:
            llm_budget_mod.reset(budget_token)


def _user_settings() -> dict:
    """settings.json, readable even when running in odd environments (the
    empty dict then keeps the shipped defaults)."""
    try:
        from dubtool.app import settings as settings_mod

        return settings_mod.load()
    except Exception:
        return {}


def _default_jobs_dir() -> Path:
    from dubtool.app.paths import jobs_dir

    try:
        return jobs_dir()
    except Exception:
        from dubtool.job import jobs_root_default

        return jobs_root_default()
