"""Regression tests for Pass 0 (auto-brief) and customizable subtitle styles."""

from __future__ import annotations

import threading
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from dubtool import config as cfg_mod
from dubtool import job as job_mod
from dubtool.app import settings as settings_mod
from dubtool.llm import auto_brief
from dubtool.llm.base import LLMError
from dubtool.stages import s7_subtitles


# ── Pass 0: Auto-Brief & Glossary ────────────────────────────────────────────

def _make_entries(n: int) -> list[dict]:
    return [{"id": i, "text": f"Dialogue line number {i + 1} with speaker Zhang San."} for i in range(n)]


def test_sample_transcript_lines_short_and_long():
    short = _make_entries(5)
    assert len(auto_brief.sample_transcript_lines(short)) == 5

    long_entries = _make_entries(120)
    sampled = auto_brief.sample_transcript_lines(long_entries, max_lines=24, max_chars=2400)
    assert 8 <= len(sampled) <= 24
    # Must cover start and end of the video
    assert sampled[0].startswith("[1] ")
    assert any(line.startswith("[120] ") for line in sampled)


def test_parse_auto_brief_reply_valid_fenced_and_cjk_filtered():
    raw = """```json
    {
      "genre": "Cổ trang kiếm hiệp",
      "tone": "Trang trọng, tự nhiên",
      "brief": "Phim kiếm hiệp cổ trang; sư phụ xưng ta - con với đồ đệ.",
      "glossary": {
        "张三": "Trương Tam",
        "李四": "李四",
        "Python": "keep original",
        "青云宗": "Thanh Vân Tông"
      }
    }
    ```"""
    parsed = auto_brief.parse_auto_brief_reply(raw)
    assert parsed["genre"] == "Cổ trang kiếm hiệp"
    assert "Trương Tam" == parsed["glossary"]["张三"]
    assert "Thanh Vân Tông" == parsed["glossary"]["青云宗"]
    assert "keep original" == parsed["glossary"]["Python"]
    # Leaked CJK value must be dropped automatically
    assert "李四" not in parsed["glossary"]


def test_parse_auto_brief_reply_rejects_empty_or_invalid():
    with pytest.raises(ValueError):
        auto_brief.parse_auto_brief_reply("not json at all")
    with pytest.raises(ValueError):
        auto_brief.parse_auto_brief_reply('{"genre": "", "tone": "", "brief": "", "glossary": {}}')


def test_merge_brief_and_glossary_user_takes_precedence():
    auto_res = {
        "genre": "Học thuật",
        "tone": "Thân thiện",
        "brief": "Video hướng dẫn lập trình.",
        "glossary": {"API": "giao diện lập trình", "Cursor": "keep original"},
    }
    brief, glossary = auto_brief.merge_brief_and_glossary(
        "Ưu tiên xưng mình - các bạn.",
        {"API": "keep original", "DubTool": "keep original"},
        auto_res,
    )
    assert brief is not None
    assert brief.startswith("Ưu tiên xưng mình - các bạn.")
    assert "Video hướng dẫn lập trình." in brief
    # User glossary wins on conflict while keeping non-conflicting auto terms
    assert glossary["API"] == "keep original"
    assert glossary["Cursor"] == "keep original"
    assert glossary["DubTool"] == "keep original"


def test_run_auto_brief_skips_short_caches_resume_and_fails_safe(tmp_path: Path):
    client = MagicMock()
    client.analyze_context.return_value = {
        "genre": "Drama",
        "tone": "Natural",
        "brief": "Xưng anh - em giữa hai nhân vật chính.",
        "glossary": {"Alex": "Alex"},
    }

    # Too few units -> skipped without calling LLM
    assert auto_brief.run_auto_brief(tmp_path, _make_entries(4), client) is None
    assert client.analyze_context.call_count == 0

    # >= MIN_UNITS_FOR_AUTO_BRIEF -> calls once and caches auto_brief.json
    entries = _make_entries(12)
    res1 = auto_brief.run_auto_brief(tmp_path, entries, client, source_lang="English")
    assert res1 is not None
    assert (tmp_path / auto_brief.AUTO_BRIEF_FILENAME).exists()
    assert client.analyze_context.call_count == 1

    # Second run reuses cache with 0 extra LLM calls
    res2 = auto_brief.run_auto_brief(tmp_path, entries, client, source_lang="English")
    assert res2 == res1
    assert client.analyze_context.call_count == 1

    # force=True bypasses cache
    auto_brief.run_auto_brief(tmp_path, entries, client, source_lang="English", force=True)
    assert client.analyze_context.call_count == 2

    # Non-fatal LLM error returns None without blocking S3
    failing_client = MagicMock()
    failing_client.analyze_context.side_effect = LLMError("temporary failure")
    assert auto_brief.run_auto_brief(tmp_path / "fail", entries, failing_client) is None

    # Cancel event propagates StageCancelled
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(job_mod.StageCancelled):
        auto_brief.run_auto_brief(tmp_path / "cancel", entries, client, cancel=cancel)


def test_auto_brief_file_retained_in_light_keep_level():
    assert auto_brief.AUTO_BRIEF_FILENAME in job_mod._LIGHT_KEEP_FILES


# ── Subtitle Style Backend (Stage 7 + Config + Settings + Hashes) ───────────

def test_hex_to_ass_color_bgr_and_alpha_inversion():
    assert s7_subtitles.normalize_hex_color("ff8800") == "#FF8800"
    assert s7_subtitles.normalize_hex_color("invalid", "#ABCDEF") == "#ABCDEF"
    assert s7_subtitles.hex_to_ass_color("#FFFFFF", 100) == "&H00FFFFFF"
    # Red (#FF0000) in ASS BGR is BB=00, GG=00, RR=FF
    assert s7_subtitles.hex_to_ass_color("#FF0000", 100) == "&H000000FF"
    # Update 22 default dark box: #000000 @ 78% opacity -> alpha 56 (0x38)
    assert s7_subtitles.hex_to_ass_color("#000000", 78) == "&H38000000"
    # Transparent (0% opacity) -> alpha 0xFF
    assert s7_subtitles.hex_to_ass_color("#112233", 0) == "&HFF332211"


def test_style_in_units_customization_and_burn_filter(tmp_path: Path):
    base = s7_subtitles.style_in_units(1080, 1920, cfg_mod.SUBTITLES_DEFAULTS)
    assert base["bg_box"] is True
    assert base["bg_opacity"] == 78
    assert base["margin_px"] == pytest.approx(1080 * 0.05)

    bigger = s7_subtitles.style_in_units(
        1080,
        1920,
        {
            "size_pct": 150,
            "vertical_pos_pct": 15,
            "text_color": "#FFEE00",
            "bg_color": "#000000",
            "bg_opacity": 0,
            "outline_color": "#102030",
        },
    )
    assert bigger["font_px"] > base["font_px"]
    assert bigger["max_line_chars"] < base["max_line_chars"]
    assert bigger["margin_px"] == pytest.approx(1080 * 0.15)
    assert bigger["bg_box"] is False
    assert bigger["bg_opacity"] == 0
    assert bigger["text_color"] == "#FFEE00"
    assert bigger["outline_color"] == "#102030"

    # Legacy margin_ratio still honored when vertical_pos_pct is absent
    legacy = s7_subtitles.style_in_units(1080, 1920, {"margin_ratio": 10})
    assert legacy["margin_px"] == pytest.approx(108.0)

    # Portrait clamp prevents huge overflow even at 200%
    portrait_big = s7_subtitles.style_in_units(1280, 720, {"size_pct": 200})
    assert portrait_big["font_px"] <= (720 / 13.0) + 0.5

    filt_box = s7_subtitles.build_burn_filter(
        "sub.srt",
        "fonts",
        "Noto Sans",
        base["font_size"],
        base["margin_v"],
        base["outline"],
        bg_box=base["bg_box"],
        text_color=base["text_color"],
        bg_color=base["bg_color"],
        bg_opacity=base["bg_opacity"],
        outline_color=base["outline_color"],
    )
    assert "BorderStyle=3" in filt_box
    assert "BackColour=&H38000000" in filt_box

    filt_outline = s7_subtitles.build_burn_filter(
        "sub.srt",
        "fonts",
        "Noto Sans",
        bigger["font_size"],
        bigger["margin_v"],
        bigger["outline"],
        bg_box=bigger["bg_box"],
        text_color=bigger["text_color"],
        bg_color=bigger["bg_color"],
        bg_opacity=bigger["bg_opacity"],
        outline_color=bigger["outline_color"],
    )
    assert "BorderStyle=1" in filt_outline
    assert "PrimaryColour=&H0000EEFF" in filt_outline
    assert "OutlineColour=&H00302010" in filt_outline


def test_settings_validation_for_pass0_and_subtitle_style():
    valid = dict(settings_mod.DEFAULTS)
    valid.update(
        {
            "auto_brief": False,
            "sub_size_pct": 125,
            "sub_vertical_pos_pct": 10,
            "sub_text_color": "#00FF88",
            "sub_bg_color": "#112233",
            "sub_bg_opacity": 0,
            "sub_outline_color": "#000000",
        }
    )
    assert settings_mod.validate(valid) == []

    bad = dict(valid)
    bad.update(
        {
            "auto_brief": "yes",
            "sub_size_pct": 999,
            "sub_vertical_pos_pct": -5,
            "sub_bg_opacity": 150,
            "sub_bg_color": "not-a-color",
        }
    )
    problems = settings_mod.validate(bad)
    assert any("auto_brief" in p for p in problems)
    assert any("sub_size_pct" in p for p in problems)
    assert any("sub_vertical_pos_pct" in p for p in problems)
    assert any("sub_bg_opacity" in p for p in problems)
    assert any("sub_bg_color" in p for p in problems)


def test_stage7_hash_invalidates_only_s7_on_subtitle_style_change(tmp_path: Path):
    video = tmp_path / "in.mp4"
    video.write_bytes(b"fake-video-content-for-hash")
    j = job_mod.Job.create(video, tmp_path / "jobs")
    c1 = cfg_mod.load(tmp_path)
    c2 = cfg_mod.load(tmp_path, {"subtitles": {"text_color": "#FFEE00", "bg_opacity": 0}})

    assert job_mod.stage_inputs_hash(j, c1, "s3") == job_mod.stage_inputs_hash(j, c2, "s3")
    assert job_mod.stage_inputs_hash(j, c1, "s6") == job_mod.stage_inputs_hash(j, c2, "s6")
    assert job_mod.stage_inputs_hash(j, c1, "s7") != job_mod.stage_inputs_hash(j, c2, "s7")


# ── GUI Widget Tests (Real PySide6 Widgets) ──────────────────────────────────

@pytest.mark.gui
def test_subtitle_style_widget_and_settings_dialog_integration(tmp_path: Path, monkeypatch):
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    assert app is not None

    from dubtool.app.ui.main_window import OptionsWidget
    from dubtool.app.ui.settings_dialog import SettingsDialog
    from dubtool.app.ui.subtitle_style import SubtitleStyleWidget

    w = SubtitleStyleWidget()
    w.load_from_settings(
        {
            "sub_size_pct": 125,
            "sub_vertical_pos_pct": 15,
            "sub_text_color": "#FFEE00",
            "sub_bg_color": "#101010",
            "sub_bg_opacity": 0,
            "sub_outline_color": "#000000",
        }
    )
    assert w.preview._size_pct == 125
    assert w.preview._vpos_pct == 15
    assert w.preview._text_color == "#FFEE00"
    assert w.preview._bg_opacity == 0
    assert w.bg_color_btn._transparent_mode is True

    out = {}
    w.write_to_settings(out)
    assert out["sub_size_pct"] == 125
    assert out["sub_vertical_pos_pct"] == 15
    assert out["sub_text_color"] == "#FFEE00"
    assert out["sub_bg_opacity"] == 0

    w.reset_to_defaults()
    assert w.preview._size_pct == 100
    assert w.preview._vpos_pct == 5
    assert w.preview._bg_opacity == 78

    # SettingsDialog opens directly to Subtitles tab and persists auto_brief + sub_*
    settings_path = tmp_path / "settings.json"
    monkeypatch.setattr(settings_mod, "path", lambda: settings_path)
    dlg = SettingsDialog(initial_tab="subtitles")
    try:
        assert dlg.tabs.currentIndex() == 2
        dlg.auto_brief_check.setChecked(False)
        dlg.subtitle_style_widget.size_combo.setCurrentIndex(
            dlg.subtitle_style_widget.size_combo.findData(125)
        )
        dlg.subtitle_style_widget.bg_opacity_combo.setCurrentIndex(
            dlg.subtitle_style_widget.bg_opacity_combo.findData(0)
        )
        dlg.apply_changes()
    finally:
        dlg.close()

    saved = settings_mod.load()
    assert saved["auto_brief"] is False
    assert saved["sub_size_pct"] == 125
    assert saved["sub_bg_opacity"] == 0

    # OptionsWidget links subtitle_style_btn enabled state with burn_check
    opts = OptionsWidget()
    opts.setChecked(True)
    opts.burn_check.setChecked(True)
    assert opts.subtitle_style_btn.isEnabled() is True
    opts.burn_check.setChecked(False)
    assert opts.subtitle_style_btn.isEnabled() is False
    # Collapsing and re-expanding must keep subtitle_style_btn disabled when burn_check is off
    opts.setChecked(False)
    opts.setChecked(True)
    assert opts.subtitle_style_btn.isEnabled() is False
    opts.close()
