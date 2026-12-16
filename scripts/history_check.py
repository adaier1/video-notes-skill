#!/usr/bin/env python3
"""Check how many previously organized notes remain in a work directory.

Rule (from the skill workflow): after finishing a video, if the folder already
contains MORE THAN 5 previously organized documents (from earlier runs), tell
the user and ASK whether to clean up the old ones. Never delete on your own.

This script is read-only by default.
  * It scans only the top level of the given directory for the fixed deliverable
    patterns produced by this skill:
        *-视频笔记.md      (structured note, one per video)
        *-逐字转录.txt     (verbatim transcript, one per video)
  * One note + its transcript counts as ONE organized document (one 套).
  * Files passed via --current are excluded (the ones just produced this run).
  * Exit codes: 0 = no prompt needed; 2 = over threshold, prompt the user.
  * Deletion happens ONLY with explicit --delete <filename> arguments (names
    the user agreed to remove); it never globs or recurses.

Usage:
    python scripts/history_check.py <out-dir> [--current <name> ...]
                                           [--threshold 5] [--json]
    python scripts/history_check.py <out-dir> --delete <name> [<name> ...]
"""
import argparse
import datetime
import json
import os
import sys

NOTE_SUFFIX = "-视频笔记.md"
TRANS_SUFFIX = "-逐字转录.txt"
DEFAULT_THRESHOLD = 5


def _base(name):
    for suf in (NOTE_SUFFIX, TRANS_SUFFIX):
        if name.endswith(suf):
            return name[: -len(suf)], suf
    return None, None


def _meta(full, name):
    st = os.stat(full)
    return {
        "name": name,
        "size_kb": round(st.st_size / 1024, 1),
        "mtime": datetime.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M"),
        "mtime_ts": st.st_mtime,
    }


def scan(out_dir, current):
    """Return (docs, others). docs is a list of per-video dicts sorted oldest first."""
    notes, transcripts = {}, {}
    for name in os.listdir(out_dir):
        full = os.path.join(out_dir, name)
        if not os.path.isfile(full):
            continue
        if name in current:
            continue
        base, suf = _base(name)
        if base is None:
            continue
        entry = _meta(full, name)
        if suf == NOTE_SUFFIX:
            notes[base] = entry
        else:
            transcripts[base] = entry

    docs = []
    for base in sorted(set(notes) | set(transcripts), key=lambda b: (
            (notes.get(b) or transcripts.get(b))["mtime_ts"])):
        n = notes.get(base)
        t = transcripts.get(base)
        docs.append({
            "base": base,
            "note": n,
            "transcript": t,
            "mtime_ts": (n or t)["mtime_ts"],
            "mtime": (n or t)["mtime"],
            "complete": bool(n and t),
        })
    docs.sort(key=lambda d: d["mtime_ts"])
    return docs


def check(out_dir, current, threshold, as_json):
    if not os.path.isdir(out_dir):
        print(f"目录不存在: {out_dir}", file=sys.stderr)
        return 1
    docs = scan(out_dir, current)
    n = len(docs)
    over = n > threshold

    if as_json:
        print(json.dumps({
            "dir": os.path.abspath(out_dir),
            "count": n,
            "threshold": threshold,
            "over_threshold": over,
            "need_ask_user": over,
            "current_excluded": sorted(current),
            "documents": [{
                "base": d["base"],
                "note": d["note"]["name"] if d["note"] else None,
                "transcript": d["transcript"]["name"] if d["transcript"] else None,
                "mtime": d["mtime"],
            } for d in docs],
        }, ensure_ascii=False, indent=2))
        return 2 if over else 0

    print(f"目录: {os.path.abspath(out_dir)}")
    if current:
        print(f"本次新增（已排除）: {', '.join(sorted(current))}")
    print(f"之前整理的文档（不在本次范围内）: {n} 篇（阈值 {threshold}）")
    for i, d in enumerate(docs, 1):
        parts = []
        if d["note"]:
            parts.append(f"笔记 {d['note']['size_kb']} KB")
        if d["transcript"]:
            parts.append(f"转录 {d['transcript']['size_kb']} KB")
        if not d["complete"]:
            parts.append("仅有其中一份")
        print(f"  {i}. {d['base']}  [{d['mtime']}]  ({' + '.join(parts)})")

    if not over:
        print(f"未超过 {threshold} 篇，无需提醒。")
        return 0

    print("")
    print(f"[需要询问用户] 当前文件夹已有 {n} 篇之前整理的视频笔记，超过 {threshold} 篇。")
    print("请停下来问用户：是否清理掉之前整理的文档？并列出上面的清单。")
    print("不要自行删除；用户明确同意后，用以下方式只删用户点名的文件：")
    print(f'  python scripts/history_check.py "{os.path.abspath(out_dir)}" --delete <文件名> ...')
    return 2


def delete(out_dir, names, current):
    """Delete only explicitly named deliverable files in out_dir (no globs)."""
    out = os.path.abspath(out_dir)
    removed, skipped = [], []
    for raw in names:
        name = os.path.basename(raw)
        full = os.path.join(out, name)
        if raw != name:
            skipped.append((raw, "只接受文件名，不接受路径"))
            continue
        if name in current:
            skipped.append((name, "本次新增的产物，不删除"))
            continue
        if _base(name)[0] is None:
            skipped.append((name, "不是视频笔记/逐字转录产物，拒绝删除"))
            continue
        if not os.path.isfile(full):
            skipped.append((name, "不存在"))
            continue
        try:
            os.remove(full)
            removed.append(name)
        except OSError as e:
            skipped.append((name, f"删除失败: {e}"))
    for n in removed:
        print(f"[删除] {n}")
    for n, why in skipped:
        print(f"[跳过] {n} — {why}")
    print(f"已删除 {len(removed)} 个文件，跳过 {len(skipped)} 个。")
    return 0 if not skipped else 1


def main():
    ap = argparse.ArgumentParser(description="检查/清理历史视频笔记文档（默认只读）")
    ap.add_argument("out_dir", help="存放笔记的工作目录")
    ap.add_argument("--current", nargs="*", default=[],
                    help="本次刚生成的文件名，计数时排除")
    ap.add_argument("--threshold", type=int, default=DEFAULT_THRESHOLD,
                    help="超过多少篇就提醒询问用户（默认 5）")
    ap.add_argument("--delete", nargs="*", default=[], metavar="FILE",
                    help="用户确认后要删除的具体文件名（仅限产物后缀，不递归）")
    ap.add_argument("--json", action="store_true", help="输出 JSON 摘要")
    args = ap.parse_args()

    current = {os.path.basename(x) for x in args.current}
    if args.delete:
        return delete(args.out_dir, args.delete, current)
    return check(args.out_dir, current, args.threshold, args.json)


if __name__ == "__main__":
    sys.exit(main())
