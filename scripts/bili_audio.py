#!/usr/bin/env python3
"""Fetch a Bilibili video's audio track and convert it to 16 kHz mono WAV.

Usage:
    python bili_audio.py BV1ryC4zuEAK --out-dir <dir> [--keep-m4s]

Prints <wav_path> on stdout, and metadata (title/duration) on stderr.
Works without login: uses the public DASH audio stream from the playurl API.
"""
import argparse
import glob
import json
import os
import shutil
import subprocess
import sys
import urllib.request

HEADERS = {
    "Referer": "https://www.bilibili.com/",
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
    ),
}


def _get_json(url, timeout=30):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def resolve_cid(bvid, page=1):
    """Return (cid, title, duration, chapter_points) for a BV id."""
    d = _get_json(f"https://api.bilibili.com/x/web-interface/view?bvid={bvid}")
    if d.get("code") != 0:
        raise RuntimeError(f"view API error: {d.get('code')} {d.get('message')}")
    data = d["data"]
    pages = data.get("pages") or []
    if page - 1 >= len(pages):
        raise RuntimeError(f"page {page} out of range (total {len(pages)})")
    cid = pages[page - 1]["cid"]
    return cid, data.get("title", ""), data.get("duration", 0)


def get_chapters(bvid, cid):
    """Official chapter markers (view_points), usable as note skeleton."""
    try:
        d = _get_json(f"https://api.bilibili.com/x/player/v2?bvid={bvid}&cid={cid}")
        return (d.get("data") or {}).get("view_points") or []
    except Exception:
        return []


def get_subtitle_url(bvid, cid):
    """Return subtitle baseUrl if the video has public subtitles, else None."""
    try:
        d = _get_json(f"https://api.bilibili.com/x/player/v2?bvid={bvid}&cid={cid}")
        subs = ((d.get("data") or {}).get("subtitle") or {}).get("subtitles") or []
        return subs[0].get("baseUrl") if subs else None
    except Exception:
        return None


def get_audio_url(bvid, cid):
    d = _get_json(
        f"https://api.bilibili.com/x/player/playurl?bvid={bvid}&cid={cid}"
        "&qn=16&fnval=16&fourk=0"
    )
    if d.get("code") != 0:
        raise RuntimeError(f"playurl API error: {d.get('code')} {d.get('message')}")
    dash = (d.get("data") or {}).get("dash") or {}
    audios = dash.get("audio") or []
    if not audios:
        raise RuntimeError("no DASH audio track (paid / login-only video?)")
    return audios[0]["baseUrl"]


def supports_aac(ffmpeg):
    try:
        p = subprocess.run(
            [ffmpeg, "-hide_banner", "-decoders"],
            capture_output=True, text=True, timeout=20,
        )
        return p.returncode == 0 and "aac" in (p.stdout + p.stderr).lower()
    except Exception:
        return False


def find_ffmpeg(extra=None):
    candidates = []
    if extra:
        candidates.append(extra)
    candidates.append(shutil.which("ffmpeg"))
    patterns = [
        "C:/Program Files/JianyingPro/*/ffmpeg.exe",
        "C:/Program Files (x86)/JianyingPro/*/ffmpeg.exe",
        "C:/ffmpeg/bin/ffmpeg.exe",
        "C:/tools/ffmpeg/bin/ffmpeg.exe",
        "C:/Users/*/AppData/Roaming/Eagle/Plugins/ffmpeg-win-x64/ffmpeg.exe",
        "C:/ProgramData/chocolatey/bin/ffmpeg.exe",
    ]
    for pat in patterns:
        candidates.extend(glob.glob(pat))
    seen = set()
    for c in candidates:
        if not c or not os.path.isfile(c):
            continue
        c = os.path.abspath(c)
        if c in seen or "ms-playwright" in c.replace("\\", "/"):
            continue  # Playwright build is --disable-everything, cannot decode AAC
        seen.add(c)
        if supports_aac(c):
            return c
    return None


def download(url, dest, timeout=240):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as resp, open(dest, "wb") as f:
        shutil.copyfileobj(resp, f)
    return dest


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("bvid", help="BV id, e.g. BV1ryC4zuEAK")
    ap.add_argument("--out-dir", default=".", help="directory for the WAV file")
    ap.add_argument("--page", type=int, default=1)
    ap.add_argument("--ffmpeg", default=None, help="explicit ffmpeg path")
    ap.add_argument("--keep-m4s", action="store_true")
    args = ap.parse_args()

    bvid = args.bvid.strip()
    if not bvid.startswith("BV"):
        raise SystemExit("expected a BV id starting with BV")

    cid, title, duration = resolve_cid(bvid, args.page)
    chapters = get_chapters(bvid, cid)
    sub_url = get_subtitle_url(bvid, cid)
    print(json.dumps({
        "bvid": bvid, "cid": cid, "title": title, "duration": duration,
        "chapters": chapters, "public_subtitle": bool(sub_url),
    }, ensure_ascii=False), file=sys.stderr)

    audio_url = get_audio_url(bvid, cid)
    os.makedirs(args.out_dir, exist_ok=True)
    m4s = os.path.join(args.out_dir, ".audio.m4s")
    wav = os.path.join(args.out_dir, ".audio16k.wav")
    download(audio_url, m4s)
    print(f"downloaded m4s: {os.path.getsize(m4s)} bytes", file=sys.stderr)

    ffmpeg = find_ffmpeg(args.ffmpeg)
    if not ffmpeg:
        raise SystemExit(
            "no ffmpeg with AAC decoder found; install a full FFmpeg build "
            "(e.g. JianyingPro bundled) or pass --ffmpeg <path>"
        )
    subprocess.run([
        ffmpeg, "-y", "-i", m4s, "-ar", "16000", "-ac", "1",
        "-c:a", "pcm_s16le", wav,
    ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if not args.keep_m4s:
        os.remove(m4s)
    print(os.path.abspath(wav))


if __name__ == "__main__":
    main()
