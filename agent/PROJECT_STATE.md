# DubTool — Project State (Single Source of Truth)

> **Cập nhật lần cuối:** 2026-12-01  
> **Mục đích:** Lưu trạng thái thực tế của dự án để giữ liên tục 100% qua các lần compact context và giữa các session. Luôn đối chiếu với `git status` / `git log` khi bắt đầu phiên mới.

---

## 1. Trạng thái Git & Phiên bản hiện tại

- **Repository:** `namtit2932k/dubtool` (public), workspace `d:\Projects\Vibe\Project_K`, build root `D:\Projects\Vibe\Project_K_build`.
- **Phiên bản đã phát hành gần nhất:** **`v1.0.23`** (commit `d71df9cabd83af7941c383e59de1360347fed77e`, 2026-11-28) — Official, đã verify đầy đủ qua `scripts/release.py 23` (`DOD_REPORT.md` 9/9 PASS, `RELEASE_EVIDENCE.txt` PASS, `verify_release.py --audit` PASS 22/22 tags, `669 passed, 2 skipped`, `DubTool-1.0.23-win64.zip` 210,111,035 B, SHA-256 `c9da0b80d0c8280a…`, `https://github.com/namtit2932k/dubtool/releases/tag/v1.0.23`).
- **Các phiên bản Official liền trước:** **`v1.0.22`** (`6ac63198`, Emerald Studio Dark UI + portrait subtitle/S3–S7 fixes), **`v1.0.21`** (`226bc5ec`, full codebase audit & Windows UIA hardening), **`v1.0.20`** (`6355909d`, FFmpeg 8.1.2 + lockfile + Gemini/Groq fixes), **`v1.0.19`** (`e04784a7`, Groq Cloud + `auto-rotate` + streaming S6 mixer), **`v1.0.18`** (`a9c4680a`, offline voice preview + UI/timing fixes), **`v1.0.17`** (`VieNeu-TTS v3 ONNX` thay thế hoàn toàn `edge-tts`).

### Công việc chưa release trên `main` (sau `v1.0.23`)

1. **Landing Page GitHub Pages (`b84dfc3`, `a0ca4a6` — đã push & deploy live):**
   - Hoàn thiện trang `site/` (7 section, chuyển ngữ EN/VI 246 khóa, hướng dẫn 4 bước `#guide`, thanh điều hướng gạch chân + mũi tên lên/xuống section, animation tự chạy không cần hover, responsive chuẩn `taste-skill` 16/16 PASS từ `1920×1080` tới `320×640`).
2. **Đang hoàn thiện trên working tree (Pass 0 + Tùy chỉnh kiểu phụ đề + Lọc đồng bộ tài liệu):**
   - **Pass 0 — AI phân tích ngữ cảnh & thuật ngữ trước khi dịch (`src/dubtool/llm/auto_brief.py`, `llm/client.py`, `stages/s3_translate.py`, `config.yaml`, `config.py`, `job.py`, `api.py`, `settings.py`, `settings_dialog.py`):**
     - Trước khi dịch các chunk ở Stage 3, nếu `translate.auto_brief` bật (mặc định `true`) và transcript có `>= 8` câu, gọi đúng 1 request LLM nhẹ trên mẫu câu đầu/giữa/cuối để rút ra thể loại, văn phong, quy tắc xưng hô nhân vật và bảng thuật ngữ/tên riêng nhất quán.
     - Cache kết quả trong `<job_dir>/auto_brief.json` (tái sử dụng khi resume, giữ lại trong `_LIGHT_KEEP_FILES`), luôn ưu tiên tuyệt đối Brief & Glossary do người dùng tự nhập, fail-safe tự bỏ qua nếu lỗi mạng/parse không nghiêm trọng, có checkbox bật/tắt trong **Cài đặt → Chung**.
   - **Tùy chỉnh kiểu phụ đề + xem trước trực tiếp (`src/dubtool/stages/s7_subtitles.py`, `app/ui/subtitle_style.py`, `settings_dialog.py`, `main_window.py`, `settings.py`, `api.py`, `i18n/`):**
     - Thêm bộ tùy chỉnh phụ đề trực quan có **khung xem trước 16:9 / 9:16 (nền sáng / tối)** theo thời gian thực: **Cỡ chữ (%)**, **Vị trí dọc (%)**, **Màu chữ**, **Độ mờ nền (0% = trong suốt không khung / 100% đặc) + Màu nền**, **Màu viền chữ** và nút **Đặt lại mặc định**.
     - Đặt trong tab mới **Cài đặt → Phụ đề** và mở nhanh bằng nút **"Kiểu phụ đề…"** ngay cạnh checkbox **Gắn phụ đề** trên màn hình chính.
     - Chuyển đổi màu `#RRGGBB` + độ mờ sang ASS `&HAABBGGRR` (`hex_to_ass_color`, mặc định `#000000` @ 78% = `&H38000000` khớp Update 22; `bg_opacity = 0` chuyển sang `BorderStyle=1` viền trong suốt), tự động hash vào `stage_inputs_hash(..., "s7")` nên đổi kiểu phụ đề chỉ chạy lại Stage 7.
   - **Lọc & đồng bộ toàn bộ tài liệu dự án:**
     - Gắn banner cảnh báo `[ARCHIVED / HISTORICAL SPEC]` đầu 16 tệp đặc tả cũ `agent/AGENT.md`, `agent/AGENT_UPDATE*.md` (nhấn mạnh đặc biệt `AGENT.md` lỗi thời toàn diện và `AGENT_UPDATE_9.md` mục author `sickyturtlez` đã bị hủy vĩnh viễn) + `docs/PROPOSAL_VIENEU_TTS.md` (đã triển khai từ `v1.0.17`).
     - Xóa bản trùng lặp lỗi thời `agent/REVIEW_NOTES.md`.
     - Đồng bộ lại toàn bộ tài liệu sống: `docs/WORKSPACE.md`, `README_BUILD.md`, `docs/ARCHITECTURE.md`, `tests/SKIPS.md`, `packaging/THIRD_PARTY.md`, `README.md`, `docs/README.vi.md`, `src/dubtool/disk_report.py`, và tệp `agent/PROJECT_STATE.md` này.

---

## 2. Tóm tắt kiến trúc & mốc kỹ thuật quan trọng đã chốt

- **Update 23 (`v1.0.23`, `docs/reports/REPORT_UPDATE_23.md`):** Vá `_completeness_pass` theo nguyên `dub_units` (kèm CJK guard & chuẩn hóa viết hoa tiếng Việt), nâng `mix.dub_gain_db` mặc định lên `+2.5 dB`, tự cuộn xuống `Tiến trình` khi bấm Tạo ở layout 1 cột, ra mắt landing page `site/`.
- **Update 22 (`v1.0.22`, `docs/reports/REPORT_UPDATE_22.md`):** Giao diện Emerald Studio (Dark Pro) tại `ui/theme.py`, phụ đề dọc `PORTRAIT_LINE_CHARS = 28` + `bg_box` mặc định + `crf: 21`, xưng hô phim truyện tự nhiên, đồng bộ icon lục giác Emerald. *(Lưu ý: tệp hướng dẫn cục bộ `docs/UI_EMERALD_STUDIO_GUIDE.md` nằm trong `.git/info/exclude`, không commit lên GitHub.)*
- **Update 21 (`v1.0.21`, `docs/reports/REPORT_UPDATE_21.md`):** Kiểm toán toàn repo (`ponytail-audit`) + kiểm thử hộp đen Windows UIA (`agent-desktop`), vá 15 nhóm lỗi bảo mật/ổn định (atomic `.part` S1/S6/S7, guard `assert_not_protected_dir` & NTFS junction, che triệt để mọi tiền tố key, sửa spin `wait_for_key`, fix lệch +24h `next_pacific_midnight`, fix `QTimer.singleShot` chống treo UIA).
- **Update 20 (`v1.0.20`, `docs/reports/REPORT_UPDATE_20.md`):** Chuẩn hóa lockfile Python 3.13 x64 (`packaging/requirements-lock.txt`, `pip==26.3`), ghim FFmpeg 8.1.2 GPL-3.0 + Noto Sans bằng SHA-256 (`packaging/vendor_manifest.json`, `scripts/fetch_vendor.py`), tách `src/dubtool/app/i18n/`, thêm `docs/ARCHITECTURE.md`, sửa kiểm tra khóa Gemini miễn phí & `_repair_untranslated_cjk`.
- **Update 19 (`v1.0.19`, `docs/reports/REPORT_UPDATE_19.md`):** Tích hợp Groq Cloud miễn phí (`qwen/qwen3.8-27b`), chế độ mặc định `auto-rotate` xoay tua toàn bộ khóa miễn phí Gemini + Groq, bộ trộn streaming `soundfile` + `numpy` theo khối 30s (RF64-safe, ~20 MB RAM), tắt LLM `punctuate` mặc định, sửa mở Explorer bằng Win32 `SHOpenFolderAndSelectItems`.
- **Update 17–18 (`v1.0.17`–`v1.0.18`):** Thay hoàn toàn `edge-tts` bằng **VieNeu-TTS v3 ONNX offline** (`v3turbo_int8` 48 kHz + `v3nano` 24 kHz, mặc định `"Trúc Ly"`), thêm nghe thử giọng offline (`voice_preview.py`), sửa timing Whisper (`repair_word_timings`).

---

## 3. Decision Log (Các quyết định cố định của chủ dự án)

| Ngày | Chủ đề | Quyết định đã chốt |
| --- | --- | --- |
| 2026-10-26 | Chữ ký số & watermark | **Bỏ hoàn toàn**, không thêm lại author watermark `sickyturtlez` trừ khi người dùng yêu cầu. |
| 2026-11-19 | `v1.0.14` release | Giữ trạng thái `pre-release, superseded` trong `docs/RELEASES.md`, không xóa/sửa lịch sử. |
| 2026-11-19 | Thư mục `agent/` | Giữ public trong repo (các tệp `AGENT*.md` cũ gắn banner `[ARCHIVED / HISTORICAL SPEC]` thay vì xóa). |
| 2026-11-20 | Giấy phép (License) | **MIT** (`Copyright (c) 2026 sickyturtlez`) cho mã nguồn app; giữ nguyên toàn văn thông báo & license bên thứ ba (FFmpeg GPL-3.0, PySide6 LGPL-3.0, VieNeu-TTS/sea-g2p/MOSS-Audio-Tokenizer-Nano Apache-2.0, soundfile/libsndfile BSD-3/LGPL). |
| 2026-11-20 | Offline TTS | Thay hoàn toàn `edge-tts` bằng **VieNeu-TTS v3 ONNX offline**. |
| 2026-11-20 | Cách phối hợp | Agent trực tiếp sửa code, chạy test và verify trong workspace; giao tiếp hoàn toàn bằng tiếng Việt theo `GEMINI.md`. |
| 2026-11-24 | Khóa sổ CI/Build | **Chính thức khóa sổ mảng CI/Build** sau Run #13 (3/3 PASS); chỉ mở lại khi có lỗi thực tế, đổi runtime/dependency, yêu cầu bảo mật hoặc quy trình phát hành. |

---

## 4. Lộ trình tiếp theo (Tùy chọn sau `v1.0.23`)

- **Phát hành `v1.0.24` (khi người dùng xác nhận):** Gom Pass 0 + Tùy chỉnh kiểu phụ đề + Lọc tài liệu thành bản release chính thức qua `scripts/release.py 24` (kèm chụp lại screenshot mới cho tab Phụ đề và cập nhật landing page nếu cần).
- **Voice Cloning (VieNeu-TTS v3):** Cho phép người dùng nạp clip giọng mẫu 3–10 giây (cần đóng gói thêm `soxr`, `kaldi-native-fbank` và tải encoder/denoiser ONNX theo yêu cầu).
- **Tăng tốc GPU (CUDA) cho Whisper & VieNeu-TTS v3:** Tuỳ chọn cho máy có GPU NVIDIA.
- **Định hướng thương mại hóa (nếu chủ dự án triển khai):** Phân tách phiên bản cộng đồng (MIT) với bản Pro/Commercial (kiểm tra license FFmpeg LGPL/system binary, thiết kế licensing/cloud credit hoặc tính năng Pro riêng).
