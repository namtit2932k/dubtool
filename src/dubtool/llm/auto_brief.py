"""Pass 0 (pre-translation AI context analysis): Auto-Brief & Glossary extraction.

Runs at most ONE lightweight LLM call on a representative sample spread across
the transcript (beginning, middle, end) before Stage 3 translates chunks in
parallel. Produces:
- a short Vietnamese-focused Video Brief (genre, tone, characters, pronoun rules),
- a consistent proper-noun / terminology glossary.

Design guarantees:
- Crash-safe & resume-safe via ``<job_dir>/auto_brief.json`` keyed by a SHA-1
  fingerprint of the transcript text.
- User-supplied brief and glossary ALWAYS take precedence over auto-extracted
  suggestions.
- Completely fail-safe: any LLM/parse/network error logs a warning and falls
  back gracefully without blocking Stage 3 (except explicit user cancel or
  request budget exhaustion).
"""

from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path
from typing import Any

from dubtool import heartbeat
from dubtool.job import StageCancelled, read_json, write_json
from dubtool.llm import budget as budget_mod
from dubtool.llm import parsing
from dubtool.llm.base import LLMError, RateLimitError

log = logging.getLogger("dubtool")

AUTO_BRIEF_FILENAME = "auto_brief.json"
MIN_UNITS_FOR_AUTO_BRIEF = 8
MAX_SAMPLE_LINES = 36
MAX_SAMPLE_CHARS = 2800
MAX_BRIEF_CHARS = 650
MAX_GLOSSARY_ITEMS = 30

AUTO_BRIEF_SYSTEM = (
    "You analyze a sampled video transcript before it is dubbed into Vietnamese. "
    "Identify the video's genre, tone, main characters/speakers, consistent "
    "Vietnamese pronoun conventions between speakers, and a clean glossary of "
    "proper names or recurring domain terms.\n"
    "Rules:\n"
    "- Never invent characters or facts not supported by the sample.\n"
    "- Keep `brief` concise (2-4 sentences, <= 500 chars), written in clear "
    "Vietnamese or English instructions suitable for a Vietnamese dubbing translator.\n"
    "- For Chinese/Japanese/Korean proper names, titles, and sects, provide "
    "standard Vietnamese / Sino-Vietnamese transliterations in `glossary` "
    "(never leave untranslated CJK/Kana/Hangul characters in glossary values).\n"
    "- For technical/brand names that Vietnamese speakers keep in English, map "
    "them to \"keep original\" in `glossary`.\n"
    "- Reply with ONLY one valid JSON object, no prose and no code fences:\n"
    '{"genre":"...","tone":"...","brief":"...","glossary":{"SourceTerm":"VietnameseTerm"}}'
)


def transcript_fingerprint(entries: list[dict[str, Any]]) -> str:
    """Stable short SHA-1 fingerprint of source transcript texts."""
    sha = hashlib.sha1()
    for e in entries:
        txt = str(e.get("text") or "").strip()
        if txt:
            sha.update(txt.encode("utf-8"))
            sha.update(b"\n")
    return sha.hexdigest()[:12]


def sample_transcript_lines(
    entries: list[dict[str, Any]],
    *,
    max_lines: int = MAX_SAMPLE_LINES,
    max_chars: int = MAX_SAMPLE_CHARS,
) -> list[str]:
    """Select representative dialogue lines spread across start, middle, and end."""
    texts = [str(e.get("text") or "").strip() for e in entries]
    texts = [t for t in texts if t]
    if not texts:
        return []
    n = len(texts)
    if n <= max_lines:
        indices = list(range(n))
    else:
        head_n = max(4, max_lines // 3)
        tail_n = max(4, max_lines // 4)
        mid_n = max(4, max_lines - head_n - tail_n)
        idx_set: list[int] = list(range(min(head_n, n)))
        # Sample contiguous 2-line pairs across the middle so dialogue turns stay readable.
        mid_start = head_n
        mid_end = max(mid_start, n - tail_n)
        span = mid_end - mid_start
        if span > 0 and mid_n > 0:
            pairs = max(1, mid_n // 2)
            for p in range(pairs):
                pos = mid_start + int((p + 0.5) * span / pairs)
                for offset in (0, 1):
                    cand = min(mid_end - 1, pos + offset)
                    if cand not in idx_set:
                        idx_set.append(cand)
        for cand in range(max(0, n - tail_n), n):
            if cand not in idx_set:
                idx_set.append(cand)
        indices = sorted(idx_set)[:max_lines]

    selected: list[str] = []
    total_chars = 0
    for i in indices:
        line = texts[i]
        if len(line) > 220:
            line = line[:217].rstrip() + "..."
        if selected and total_chars + len(line) > max_chars:
            break
        selected.append(f"[{i + 1}] {line}")
        total_chars += len(line)
    return selected


def parse_auto_brief_reply(raw_text: str) -> dict[str, Any]:
    """Parse and sanitize the Pass 0 JSON object."""
    cleaned = parsing.strip_code_fences(raw_text or "").strip()
    if not cleaned:
        raise ValueError("empty auto-brief reply")
    try:
        obj = json.loads(cleaned)
    except json.JSONDecodeError:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start < 0 or end <= start:
            raise ValueError("auto-brief reply is not a JSON object")
        obj = json.loads(cleaned[start : end + 1])
    if not isinstance(obj, dict):
        raise ValueError("auto-brief reply must be a JSON object")

    genre = str(obj.get("genre") or "").strip()[:80]
    tone = str(obj.get("tone") or "").strip()[:120]
    brief = str(obj.get("brief") or "").strip()
    if len(brief) > MAX_BRIEF_CHARS:
        brief = brief[: MAX_BRIEF_CHARS - 1].rstrip() + "…"

    raw_glossary = obj.get("glossary")
    glossary: dict[str, str] = {}
    if isinstance(raw_glossary, dict):
        for k, v in raw_glossary.items():
            if len(glossary) >= MAX_GLOSSARY_ITEMS:
                break
            ks = str(k or "").strip()
            vs = str(v or "").strip()
            if not ks or not vs or len(ks) > 80 or len(vs) > 100:
                continue
            if vs.lower() == "keep original":
                glossary[ks] = "keep original"
                continue
            # Reject glossary values that still leak untranslated CJK/Kana/Hangul.
            if parsing.find_untranslated_cjk([{"id": 0, "vi": vs}]):
                continue
            glossary[ks] = vs

    if not brief and not glossary:
        raise ValueError("auto-brief produced neither brief nor glossary")

    return {
        "genre": genre,
        "tone": tone,
        "brief": brief,
        "glossary": glossary,
    }


def merge_brief_and_glossary(
    user_brief: str | None,
    user_glossary: dict[str, str] | None,
    auto_result: dict[str, Any] | None,
) -> tuple[str | None, dict[str, str]]:
    """Combine user inputs with Pass 0 suggestions (user ALWAYS takes precedence)."""
    ub = (user_brief or "").strip()
    ug = dict(user_glossary or {})
    if not auto_result:
        return (ub or None), ug

    ag = auto_result.get("glossary") or {}
    merged_glossary: dict[str, str] = {}
    if isinstance(ag, dict):
        for k, v in ag.items():
            ks = str(k or "").strip()
            vs = str(v or "").strip()
            if ks and vs:
                merged_glossary[ks] = vs
    merged_glossary.update(ug)

    ab = str(auto_result.get("brief") or "").strip()
    genre = str(auto_result.get("genre") or "").strip()
    tone = str(auto_result.get("tone") or "").strip()
    header_parts = [p for p in (genre, tone) if p]
    auto_block = ab
    if header_parts and ab and header_parts[0].lower() not in ab.lower():
        auto_block = f"[{' · '.join(header_parts)}] {ab}"
    elif header_parts and not ab:
        auto_block = " · ".join(header_parts)

    if ub and auto_block:
        merged_brief = f"{ub}\n\nAuto-detected context (secondary to user brief above):\n{auto_block}"
    else:
        merged_brief = ub or auto_block or None
    return merged_brief, merged_glossary


def run_auto_brief(
    job_dir: Path,
    entries: list[dict[str, Any]],
    client,
    *,
    source_lang: str = "English",
    user_brief: str | None = None,
    force: bool = False,
    cancel=None,
) -> dict[str, Any] | None:
    """Execute or load cached Pass 0 analysis. Never raises on non-fatal errors."""
    if len(entries) < MIN_UNITS_FOR_AUTO_BRIEF:
        return None
    sample = sample_transcript_lines(entries)
    if len(sample) < 3:
        return None

    fp = transcript_fingerprint(entries)
    cache_path = Path(job_dir) / AUTO_BRIEF_FILENAME
    if not force and cache_path.exists():
        try:
            cached = read_json(cache_path)
            if isinstance(cached, dict) and cached.get("fingerprint") == fp:
                log.info(
                    "s3: Pass 0 auto-brief loaded from cache (%d chars, %d glossary terms)",
                    len(str(cached.get("brief") or "")),
                    len(cached.get("glossary") or {}),
                )
                return cached
        except Exception:
            pass

    if cancel is not None and cancel.is_set():
        raise StageCancelled("s3: cancelled before Pass 0")

    try:
        from dubtool.app import i18n

        heartbeat.emit(i18n.tr("s3.pass0_running"))
    except Exception:
        pass

    parts = [f"Source language: {source_lang}."]
    if (user_brief or "").strip():
        parts.append(
            "User-provided brief (respect this; only add missing character names, "
            "pronoun conventions, and recurring terms):\n" + str(user_brief).strip()[:400]
        )
    parts.append(
        "Sampled transcript lines from start, middle, and end of the video:\n"
        + "\n".join(sample)
    )
    parts.append(
        'Return ONLY JSON: {"genre":"...","tone":"...","brief":"...","glossary":{"Source":"Vietnamese"}}'
    )
    user_prompt = "\n\n".join(parts)

    try:
        result = client.analyze_context(AUTO_BRIEF_SYSTEM, user_prompt, parse_auto_brief_reply)
    except (StageCancelled, budget_mod.BudgetExhausted):
        raise
    except (LLMError, RateLimitError, ValueError, Exception) as exc:
        log.warning("s3: Pass 0 auto-brief skipped (%s) — continuing Stage 3 normally", exc)
        return None

    payload = {
        "fingerprint": fp,
        "source_lang": source_lang,
        "genre": result.get("genre") or "",
        "tone": result.get("tone") or "",
        "brief": result.get("brief") or "",
        "glossary": result.get("glossary") or {},
    }
    try:
        write_json(cache_path, payload)
    except Exception:
        log.warning("s3: could not write %s (non-fatal)", cache_path.name)
    log.info(
        "s3: Pass 0 auto-brief generated (genre=%r, brief=%d chars, glossary=%d terms)",
        payload["genre"],
        len(payload["brief"]),
        len(payload["glossary"]),
    )
    return payload
