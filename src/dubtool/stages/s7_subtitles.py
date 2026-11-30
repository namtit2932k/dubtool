"""Stage 7: subtitle export and burned-in Vietnamese subtitles.

AGENT_UPDATE.md 3 + AGENT_UPDATE_2.md 3 + AGENT_UPDATE_3.md section 2:
- The soft output.vi.srt is always written.
- libass sizes for SRT are computed on a virtual 288-px frame and scaled by
  video_height/288, so we choose intended *pixel* sizes (font height/ratio,
  margin height/margin_ratio, outline max(1, height/540)) and convert them
  with subtitles.px_to_ass_units. `original_size` has no effect and is not
  used.
- Cues follow schedule.json when it exists (clip playback schedule);
- Burning re-encodes video; --no-burn keeps the video stream copied.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import time
from pathlib import Path

from dubtool import audio_utils, proc, subtitles as subs
from dubtool.job import read_json

log = logging.getLogger("dubtool")

_HEX_COLOR_RE = re.compile(r"^#?([0-9A-Fa-f]{6})$")


def normalize_hex_color(value: str | None, default: str = "#FFFFFF") -> str:
    """Normalize a hex RGB string to uppercase ``#RRGGBB``."""
    m = _HEX_COLOR_RE.fullmatch(str(value or "").strip())
    if not m:
        return default.upper()
    return "#" + m.group(1).upper()


def hex_to_ass_color(hex_rgb: str | None, opacity_pct: int | float = 100, *, default: str = "#FFFFFF") -> str:
    """Convert ``#RRGGBB`` + opacity (0=transparent, 100=opaque) to ASS ``&HAABBGGRR``."""
    clean = normalize_hex_color(hex_rgb, default=default)
    r = int(clean[1:3], 16)
    g = int(clean[3:5], 16)
    b = int(clean[5:7], 16)
    op = max(0.0, min(100.0, float(opacity_pct)))
    ass_alpha = int(round((100.0 - op) * 255.0 / 100.0))
    ass_alpha = max(0, min(255, ass_alpha))
    return f"&H{ass_alpha:02X}{b:02X}{g:02X}{r:02X}"


def build_burn_filter(
    srt_name: str,
    fontsdir: str,
    font_name: str,
    font_size: float,
    margin_v: float,
    outline: float,
    *,
    bg_box: bool = False,
    text_color: str = "#FFFFFF",
    bg_color: str = "#000000",
    bg_opacity: int | None = None,
    outline_color: str = "#000000",
) -> str:
    """Pure: the libass subtitles filter string for burning.

    Sizes must already be converted to libass units (px_to_ass_units).
    Supports custom text color, outline color, and translucent/opaque/transparent
    background box. When ``bg_opacity`` is omitted, ``bg_box=True`` defaults to
    78% opacity (``&H38000000``) and ``bg_box=False`` to 0% (transparent).
    """
    eff_opacity = (78 if bg_box else 0) if bg_opacity is None else max(0, min(100, int(bg_opacity)))
    primary_ass = hex_to_ass_color(text_color, 100, default="#FFFFFF")
    if eff_opacity > 0:
        box_ass = hex_to_ass_color(bg_color, eff_opacity, default="#000000")
        style = (
            f"FontName={font_name},FontSize={font_size:.2f},"
            f"PrimaryColour={primary_ass},OutlineColour={box_ass},"
            f"BackColour={box_ass},BorderStyle=3,Outline={outline:.2f},"
            f"Shadow=0,Alignment=2,MarginV={margin_v:.2f}"
        )
    else:
        outline_ass = hex_to_ass_color(outline_color, 100, default="#000000")
        style = (
            f"FontName={font_name},FontSize={font_size:.2f},"
            f"PrimaryColour={primary_ass},OutlineColour={outline_ass},"
            f"BorderStyle=1,Outline={outline:.2f},Shadow=0,Alignment=2,"
            f"MarginV={margin_v:.2f}"
        )
    return f"subtitles={srt_name}:fontsdir={fontsdir}:force_style='{style}'"


def style_in_units(height: int, width: int, cfg: dict) -> dict:
    """Intended pixel sizes -> libass units, plus colors and line width."""
    height = int(height or 720)
    width = int(width or 0)
    size_ratio = float(cfg.get("size_ratio", 24))
    size_pct = max(50.0, min(200.0, float(cfg.get("size_pct", 100))))
    size_scale = size_pct / 100.0
    font_px = (height / size_ratio) * size_scale
    # On portrait videos (height > width, e.g. 720x1280 or 1080x1920), scaling
    # purely by height makes glyphs 3x wider relative to frame width and forces
    # libass to wrap 2-line cues into 4 tall lines. Cap by width / 20 (scaled
    # modestly with size_pct, never exceeding width / 13) so portrait lines stay
    # legible without overflowing horizontally.
    if width > 0 and height > width:
        portrait_cap = min((width / 20.0) * size_scale, width / 13.0)
        font_px = min(font_px, portrait_cap)
    font_px = max(font_px, 8 * subs.LIBASS_SRT_PLAYRES_Y / height)

    if cfg.get("vertical_pos_pct") is not None:
        vpos_pct = max(0.0, min(40.0, float(cfg.get("vertical_pos_pct", 5))))
        margin_px = max(height * (vpos_pct / 100.0), 2 * subs.LIBASS_SRT_PLAYRES_Y / height)
    else:
        margin_px = max(height / float(cfg.get("margin_ratio", 18)), 2 * subs.LIBASS_SRT_PLAYRES_Y / height)

    outline_px = max(1.0, ((min(width, height) if width > 0 else height) / 540.0) * max(0.8, size_scale))
    max_line_chars = subs.default_line_chars(width or 1, height, cfg.get("max_line_chars"))
    # Shrink line wrap budget gently when user enlarges subtitle size past 110%.
    if size_scale > 1.1 and not cfg.get("max_line_chars"):
        max_line_chars = max(18, int(round(max_line_chars / (size_scale ** 0.7))))

    raw_bg_box = cfg.get("bg_box", True)
    if cfg.get("bg_opacity") is not None:
        bg_opacity = max(0, min(100, int(cfg.get("bg_opacity"))))
        # Respect explicit legacy bg_box=False if caller only overrode bg_box.
        if raw_bg_box is False and "bg_opacity" not in cfg:
            bg_opacity = 0
    else:
        bg_opacity = 78 if bool(raw_bg_box) else 0
    bg_box = bg_opacity > 0

    return {
        "font_px": font_px,
        "font_size": subs.px_to_ass_units(font_px, height),
        "margin_px": margin_px,
        "margin_v": subs.px_to_ass_units(margin_px, height),
        "outline_px": outline_px,
        "outline": subs.px_to_ass_units(outline_px, height),
        "max_line_chars": max_line_chars,
        "bg_box": bg_box,
        "bg_opacity": bg_opacity,
        "text_color": normalize_hex_color(cfg.get("text_color"), "#FFFFFF"),
        "bg_color": normalize_hex_color(cfg.get("bg_color"), "#000000"),
        "outline_color": normalize_hex_color(cfg.get("outline_color"), "#000000"),
    }


def _load_schedule(job) -> list[dict] | None:
    schedule_path = job.dir / "schedule.json"
    if not schedule_path.exists():
        return None
    try:
        schedule = read_json(schedule_path)
    except Exception:
        return None
    return schedule if isinstance(schedule, list) else None


def run(job, config, force: bool = False, cancel=None) -> None:
    audio_utils.require_ffmpeg()
    cfg = config.subtitles

    # Update 12 task 3: in sentence mode the cues come from the dub units
    # (a long sentence becomes several consecutive cues with proportional
    # times); segment mode keeps the old per-segment cues. Both files are
    # read through this module's read_json (patch-friendly for tests).
    from dubtool.dub_units import granularity_for_job, units_path

    mode = granularity_for_job(job, config)
    entries = None
    if units_path(job).exists():
        loaded = read_json(units_path(job))
        if isinstance(loaded, list) and loaded:
            mode, entries = "sentence", loaded
    if entries is None:
        entries = read_json(job.translated_path)
    if not isinstance(entries, list) or not entries:
        raise RuntimeError("no translation data — rerun stage s3")

    # 1. Soft subtitles (always).
    schedule = _load_schedule(job)
    info = audio_utils.probe_video_info(job.output_nosubs_path)
    style = style_in_units(int(info.get("height") or 720), int(info.get("width") or 0), cfg)
    srt_text = subs.build_srt(
        entries, job.fitted_dir, schedule=schedule,
        max_line_chars=style["max_line_chars"],
        split_long_units=(mode == "sentence"),
    )
    job.srt_path.write_text(srt_text, encoding="utf-8", newline="\r\n")
    log.info("s7: wrote %s (%d cues)", job.srt_path.name, srt_text.count("-->"))

    base = job.output_nosubs_path
    out = job.output_path
    if not cfg.get("burn", True):
        if not out.exists() or force:
            shutil.copyfile(str(base), str(out))
            log.info("s7: burning disabled — copied video stream unchanged")
        return
    if out.exists() and not force:
        log.info("s7: output.mp4 already burned, skipping")
        return

    # 2. Burn.
    found = subs.find_system_font(cfg.get("font", "Arial"))
    if found is None:
        raise RuntimeError(
            "no Vietnamese-capable font found (Arial/Segoe UI/Tahoma). "
            "Install one or set subtitles.font in config.yaml."
        )
    font_file, font_name = found
    job.fonts_dir.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(str(font_file), str(job.fonts_dir / font_file.name))

    log.info(
        "s7: burn style: FontName=%s, %d px font -> %.2f units, %d px margin -> %.2f units, "
        "%.1f px outline -> %.2f units, max_line_chars=%d",
        font_name,
        style["font_px"], style["font_size"], style["margin_px"], style["margin_v"],
        style["outline_px"], style["outline"], style["max_line_chars"],
    )
    graph = build_burn_filter(
        srt_name=job.srt_path.name,
        fontsdir=job.fonts_dir.name,
        font_name=font_name,
        font_size=style["font_size"],
        margin_v=style["margin_v"],
        outline=style["outline"],
        bg_box=bool(style.get("bg_box", True)),
        text_color=str(style.get("text_color", "#FFFFFF")),
        bg_color=str(style.get("bg_color", "#000000")),
        bg_opacity=int(style.get("bg_opacity", 78 if style.get("bg_box", True) else 0)),
        outline_color=str(style.get("outline_color", "#000000")),
    )

    tmp_out = job.dir / "output.tmp.mp4"
    if tmp_out.exists():
        tmp_out.unlink()
    preset = str(cfg.get("preset", "medium")) or "medium"
    cmd = [
        audio_utils.ffmpeg_bin(), "-y",
        "-i", base.name,
        "-vf", graph,
        "-c:v", "libx264",
        "-crf", str(int(cfg.get("crf", 21))),
        "-preset", preset,
        "-pix_fmt", "yuv420p",
        "-c:a", "copy",
        "-movflags", "+faststart",
        tmp_out.name,
    ]
    threads = int(getattr(config, "encode_threads", 0) or 0)
    if threads > 0:
        cmd[-1:-1] = ["-threads", str(threads)]
    started = time.monotonic()
    try:
        result = proc.run(cmd, cwd=str(job.dir), cancel=cancel, low_priority=True)
        seconds = time.monotonic() - started
        if result.returncode != 0:
            tail = (result.stderr or "").strip().splitlines()[-8:]
            raise RuntimeError("burn failed: " + " | ".join(tail))
        os.replace(str(tmp_out), str(out))
    finally:
        tmp_out.unlink(missing_ok=True)
    log.info("s7: burned subtitles into %s in %.1fs", out.name, seconds)
