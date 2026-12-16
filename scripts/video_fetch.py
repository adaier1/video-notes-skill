#!/usr/bin/env python3
"""Fetch any supported video platform via yt-dlp: subtitle first, audio fallback.

Handles B站 / 抖音 / TikTok / YouTube / 小红书 / 微博 / AcFun ... (anything yt-dlp
supports), so the skill is no longer tied to Bilibili.

Strategy:
  1. yt-dlp --dump-single-json -> metadata (title/duration/chapters/subtitle tracks)
  2. If a subtitle track exists, download it (.vtt/.srt) and convert to plain
     text with [mm:ss] timestamps -> no ASR needed.
  3. If none, extract the best audio stream, convert to 16 kHz mono WAV via
     ffmpeg -> feed to transcribe.py.

Usage:
    python video_fetch.py "<URL>" --out-dir <dir> [--cookies-from-browser chrome]
                          [--yt-dlp <path>] [--prefer-lang zh-Hans,zh,en]
                          [--force-audio] [--flat-subs]

stdout (last line): JSON with paths + which route was taken.
stderr: progress and metadata.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys

SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUNDLED_YTDLP = os.path.join(SKILL_DIR, ".asr_env", "yt-dlp", "yt-dlp.exe")


def find_ytdlp(explicit=None):
    if explicit and os.path.isfile(explicit):
        return os.path.abspath(explicit)
    cands = [BUNDLED_YTDLP, shutil.which("yt-dlp"), shutil.which("yt-dlp.exe")]
    for c in cands:
        if c and os.path.isfile(c):
            return os.path.abspath(c)
    return None


def find_ffmpeg(explicit=None):
    if explicit and os.path.isfile(explicit):
        return explicit
    bundled = os.path.join(SKILL_DIR, ".asr_env", "ffmpeg")
    for d in [bundled]:
        for n in ("ffmpeg.exe", "ffmpeg"):
            p = os.path.join(d, n)
            if os.path.isfile(p):
                return p
    return shutil.which("ffmpeg")


def ts(sec):
    try:
        sec = int(float(sec))
    except Exception:
        return "00:00"
    return f"{sec // 60:02d}:{sec % 60:02d}"


def subtitle_to_text(src, dest):
    """Convert VTT/SRT/JSON3 subtitle to [mm:ss] plain text. Strips tags."""
    raw = open(src, encoding="utf-8", errors="ignore").read()

    # JSON3 (bilibili AI subs often use this)
    if raw.lstrip().startswith("{"):
        try:
            d = json.loads(raw)
            lines = []
            for ev in d.get("events", []):
                txt = "".join(s.get("utf8", "") for s in ev.get("segs", []))
                txt = txt.strip()
                if txt and txt != "\n":
                    lines.append(f"[{ts(ev.get('tStartMs', 0) / 1000)}] {txt}")
            open(dest, "w", encoding="utf-8").write("\n".join(lines))
            return len(lines)
        except Exception:
            pass

    lines = []
    blocks = re.split(r"\n\s*\n", raw.replace("\r\n", "\n"))
    for b in blocks:
        b = b.strip()
        if not b or b.upper().startswith("WEBVTT") or b.upper().startswith("NOTE"):
            continue
        m = re.search(r"(\d{1,2}:\d{2}(?::\d{2})?[.,]\d{1,3})\s*-->\s*"
                      r"(\d{1,2}:\d{2}(?::\d{2})?[.,]\d{1,3})", b)
        if not m:
            continue
        start = m.group(1)
        parts = start.replace(",", ".").split(":")
        secs = 0
        for p in parts:
            secs = secs * 60 + float(p)
        body = b[m.end():]
        body = re.sub(r"<[^>]+>", "", body)                 # VTT tags
        body = re.sub(r"\{\\[^}]+\}", "", body)              # karaoke tags
        body = " ".join(body.split())
        if body:
            lines.append(f"[{ts(secs)}] {body}")
    open(dest, "w", encoding="utf-8").write("\n".join(lines))
    return len(lines)


def run(cmd, log):
    p = subprocess.run(cmd, capture_output=True, text=True, errors="ignore")
    if p.stdout:
        log.write(p.stdout)
    if p.stderr:
        log.write(p.stderr)
    return p


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("url", help="video URL (any yt-dlp supported platform)")
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--yt-dlp", default=None, help="yt-dlp path (auto-detected if omitted)")
    ap.add_argument("--ffmpeg", default=None, help="ffmpeg path (auto-detected if omitted)")
    ap.add_argument("--cookies-from-browser", default="",
                    help="e.g. chrome / firefox / edge -- needed for 抖音/YouTube/B站字幕")
    ap.add_argument("--cookies", default="", help="Netscape cookies.txt path")
    ap.add_argument("--prefer-lang", default="zh-Hans,zh-CN,zh,ai-zh,en",
                    help="comma-separated subtitle language preference")
    ap.add_argument("--force-audio", action="store_true",
                    help="skip subtitle detection, always go the ASR route")
    ap.add_argument("--flat-subs", action="store_true",
                    help="don't download auto-generated subtitles")
    ap.add_argument("--no-check-certificates", action="store_true")
    args = ap.parse_args()

    yt = find_ytdlp(args.yt_dlp)
    if not yt:
        raise SystemExit("yt-dlp 未安装。运行 bootstrap_asr.py 或把 yt-dlp 放到 .asr_env/yt-dlp/，"
                         "或用 --yt-dlp 指定路径")
    ffmpeg = find_ffmpeg(args.ffmpeg)
    os.makedirs(args.out_dir, exist_ok=True)
    log = open(os.path.join(args.out_dir, ".fetch.log"), "w", encoding="utf-8")

    common = [yt, "--no-warnings", "--no-playlist"]
    if args.cookies_from_browser:
        common += ["--cookies-from-browser", args.cookies_from_browser]
    if args.cookies:
        common += ["--cookies", args.cookies]
    if args.no_check_certificates:
        common += ["--no-check-certificates"]

    # 1) metadata
    log.write("=== dump metadata ===\n")
    p = run(common + ["--dump-single-json", "--skip-download", args.url], log)
    if p.returncode != 0 or not p.stdout.strip():
        log.close()
        print(json.dumps({"error": "metadata_failed",
                          "hint": "若提示需要登录/cookie，加 --cookies-from-browser chrome；"
                                  "抖音需先在浏览器打开一次生成反爬 cookie；"
                                  "YouTube 可能需更新 yt-dlp / 用备用账号 cookie。",
                          "log": os.path.join(args.out_dir, ".fetch.log")}, ensure_ascii=False))
        return 2
    meta = json.loads(p.stdout.strip().splitlines()[-1])
    subs = meta.get("subtitles") or {}
    autos = meta.get("automatic_captions") or {}
    chapters = meta.get("chapters") or []
    print(json.dumps({
        "stage": "metadata", "title": meta.get("title", ""),
        "duration": meta.get("duration"), "uploader": meta.get("uploader", ""),
        "subtitle_langs": list(subs.keys())[:12],
        "auto_caption_langs": list(autos.keys())[:12],
        "chapters": len(chapters), "extractor": meta.get("extractor_key", ""),
    }, ensure_ascii=False), file=sys.stderr)

    chosen = None
    prefs = [x.strip() for x in args.prefer_lang.split(",") if x.strip()]
    if not args.force_audio:
        for lang in prefs:
            for track in (subs, autos):
                if lang in track and track[lang]:
                    chosen = (lang, track[lang], "auto" if track is autos else "manual")
                    break
            if chosen:
                break
        if not chosen and not args.flat_subs:
            for track in (subs, autos):
                for lang, fmts in track.items():
                    if fmts and not lang.startswith("live"):
                        chosen = (lang, fmts, "auto" if track is autos else "manual")
                        break
                if chosen:
                    break

    out = {"title": meta.get("title", ""), "duration": meta.get("duration"),
           "uploader": meta.get("uploader", ""), "webpage_url": meta.get("webpage_url", args.url),
           "chapters": [{"from": int(c.get("start_time", 0)), "to": int(c.get("end_time", 0)),
                         "content": c.get("title", "")} for c in chapters],
           "extractor": meta.get("extractor_key", "")}

    # 2a) subtitle route
    if chosen:
        lang, formats, kind = chosen
        ext = "vtt"
        for f in formats:
            if f.get("ext") in ("vtt", "srt", "json3"):
                ext = f["ext"]
                break
        subfile = os.path.join(args.out_dir, f"subs.{lang}.{ext}")
        log.write(f"\n=== download subtitle {lang} ({kind}) ===\n")
        scmd = common + ["--skip-download", "--write-subs" if kind == "manual" else "--write-auto-subs",
                         "--sub-langs", lang, "--sub-format", ext, "-o",
                         os.path.join(args.out_dir, "subs.%(ext)s"), args.url]
        sret = run(scmd, log)
        candidates = [os.path.join(args.out_dir, f) for f in os.listdir(args.out_dir)
                      if f.startswith("subs.") and f.endswith((".vtt", ".srt", ".json3"))]
        if candidates and os.path.getsize(candidates[0]) > 0:
            txt = os.path.join(args.out_dir, "transcript_from_subs.txt")
            n = subtitle_to_text(candidates[0], txt)
            out.update({"route": "subtitle", "language": lang, "subtitle_kind": kind,
                        "subtitle_file": candidates[0], "text": txt, "lines": n,
                        "note": "AI 字幕属自动转写，非逐字原文" if kind == "auto" else ""})
            log.close()
            print(json.dumps(out, ensure_ascii=False))
            return 0
        log.write(f"subtitle download rc={sret.returncode}\n")

    # 2b) audio route
    log.write("\n=== download audio ===\n")
    m4a = os.path.join(args.out_dir, ".audio.%(ext)s")
    acmd = common + ["-x", "--audio-format", "best", "--audio-quality", "0",
                     "-o", m4a, args.url]
    if ffmpeg:
        acmd += ["--ffmpeg-location", os.path.dirname(ffmpeg)]
    aret = run(acmd, log)
    audio_files = [os.path.join(args.out_dir, f) for f in os.listdir(args.out_dir)
                   if f.startswith(".audio.") and not f.endswith((".log", ".wav"))]
    if aret.returncode != 0 or not audio_files:
        log.close()
        print(json.dumps({"error": "audio_failed",
                          "hint": "检查 yt-dlp 是否最新、链接是否需登录/cookie；"
                                  "抖音要 fresh cookie，YouTube 可能有 bot 校验。",
                          "log": os.path.join(args.out_dir, ".fetch.log")}, ensure_ascii=False))
        return 3
    if not ffmpeg:
        log.close()
        print(json.dumps({"error": "no_ffmpeg", "audio": audio_files[0],
                          "hint": "需要 ffmpeg 转 16 kHz WAV"}, ensure_ascii=False))
        return 4
    wav = os.path.join(args.out_dir, ".audio16k.wav")
    run([ffmpeg, "-y", "-i", audio_files[0], "-ar", "16000", "-ac", "1",
         "-c:a", "pcm_s16le", wav], log)
    if not os.path.isfile(wav):
        log.close()
        print(json.dumps({"error": "wav_conversion_failed",
                          "log": os.path.join(args.out_dir, ".fetch.log")}, ensure_ascii=False))
        return 5
    out.update({"route": "audio", "audio": audio_files[0], "wav": wav,
                "hint": "无字幕，走 Whisper 转录；把 wav 传给 transcribe.py"})
    log.close()
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
