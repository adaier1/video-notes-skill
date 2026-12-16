#!/usr/bin/env python3
"""Clean up intermediate files produced while making video notes.

Safety design:
  * Only deletes a fixed whitelist of file names/patterns that THIS skill
    creates (audio downloads, subtitle downloads, ASR intermediates, logs).
  * Never touches the final deliverables (*-视频笔记.md / *-逐字转录.txt),
    never recurses into subdirectories, never deletes unrelated user files.
  * --dry-run previews exactly what would be removed.

Usage:
    python scripts/cleanup.py <out-dir> [--dry-run] [--keep-wav]

Typical flow: after the notes are written (Step 5/6), run this on the same
--out-dir that was passed to video_fetch.py / bili_audio.py / transcribe.py.
"""
import argparse
import fnmatch
import os
import sys

# Exact intermediate filenames created by bili_audio.py / transcribe.py / video_fetch.py
EXACT = {
    ".audio.m4s", ".audio16k.wav", ".audio.wav", ".fetch.log",
    "transcript.txt", "segments.json", "transcript_from_subs.txt",
}

# Globs for intermediates (subtitle tracks, yt-dlp audio outputs, partial downloads)
GLOBS = [
    ".audio.*",            # .audio.m4a / .audio.webm / .audio.opus ...
    "subs.*.vtt", "subs.*.srt", "subs.*.json3", "subs.*.ttml",
    "*.part", "*.ytdl", "*.frag",
]

# Never delete these, even if a pattern would otherwise match.
PROTECT_SUFFIX = ("-视频笔记.md", "-逐字转录.txt")


def is_protected(name):
    return name.endswith(PROTECT_SUFFIX)


def collect(out_dir, keep_wav):
    targets = []
    if not os.path.isdir(out_dir):
        return targets
    for name in os.listdir(out_dir):
        full = os.path.join(out_dir, name)
        if not os.path.isfile(full) or is_protected(name):
            continue
        hit = name in EXACT or any(fnmatch.fnmatch(name, g) for g in GLOBS)
        if keep_wav and name.lower().endswith(".wav"):
            hit = False
        if hit:
            targets.append(full)
    return sorted(targets)


def main():
    ap = argparse.ArgumentParser(description="清理视频整理过程中的中间文件")
    ap.add_argument("out_dir", help="传给 video_fetch.py / transcribe.py 的那个工作目录")
    ap.add_argument("--dry-run", action="store_true", help="只列出会删的文件，不实际删除")
    ap.add_argument("--keep-wav", action="store_true", help="保留 WAV（比如还想再转录一次）")
    args = ap.parse_args()

    out = os.path.abspath(args.out_dir)
    if not os.path.isdir(out):
        raise SystemExit(f"目录不存在: {out}")
    # Refuse to clean skill/env dirs even if pointed there by mistake.
    normalized = out.replace("\\", "/").lower()
    if normalized.endswith("/.asr_env") or "/.asr_env/" in normalized:
        raise SystemExit("拒绝清理 .asr_env（持久化环境，不是临时文件）")

    targets = collect(out, args.keep_wav)
    if not targets:
        print("没有需要清理的中间文件。")
        return 0

    for p in targets:
        size = os.path.getsize(p)
        verb = "[预览]" if args.dry_run else "[删除]"
        print(f"{verb} {p} ({size // 1024} KiB)")

    if args.dry_run:
        print(f"共 {len(targets)} 个文件（预览，未删除）。")
        return 0

    errors = []
    for p in targets:
        try:
            os.remove(p)
        except OSError as e:
            errors.append(f"{p}: {e}")
    print(f"已清理 {len(targets) - len(errors)} 个中间文件。")
    print("保留的最终产物："
          + (", ".join(n for n in os.listdir(out)
                       if n.endswith(PROTECT_SUFFIX)) or "（无）"))
    if errors:
        print("删除失败：", file=sys.stderr)
        for e in errors:
            print("  " + e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
