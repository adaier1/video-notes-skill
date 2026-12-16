#!/usr/bin/env python3
"""Inspect and update the persisted ASR environment (models / ffmpeg / whisper / deps).

The bootstrap script is install-once: it skips files that already exist. Use
this script when something needs to be upgraded or swapped. Every update keeps
a timestamped backup so it can be rolled back.

Usage:
    python update_env.py --check [--online]
    python update_env.py --ffmpeg <path-to-ffmpeg.exe-or-its-dir>
    python update_env.py --model <whisper-model-name | https-url | local .pt path>
    python update_env.py --whisper
    python update_env.py --rollback ffmpeg|model|whisper

Examples:
    python update_env.py --check
    python update_env.py --ffmpeg "<你的完整版 ffmpeg 目录>"
    python update_env.py --model large-v3
    python update_env.py --rollback model
"""
import argparse
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request

SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENV_DIR = os.path.join(SKILL_DIR, ".asr_env")
MANIFEST = os.path.join(ENV_DIR, "asr_env.json")
WHISPER_ZIP = "https://github.com/openai/whisper/archive/refs/heads/main.zip"
GYAN_BUILDS_PAGE = "https://www.gyan.dev/ffmpeg/builds/"


def now():
    return dt.datetime.now().strftime("%Y%m%d-%H%M%S")


def load_manifest():
    if not os.path.isfile(MANIFEST):
        raise SystemExit(f"环境清单不存在: {MANIFEST}\n请先运行 bootstrap_asr.py 搭建环境")
    with open(MANIFEST, encoding="utf-8") as f:
        return json.load(f)


def save_manifest(m):
    with open(MANIFEST, "w", encoding="utf-8") as f:
        json.dump(m, f, ensure_ascii=False, indent=2)


def sha256short(path, n=12):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()[:n]


def ffmpeg_version(exe):
    try:
        p = subprocess.run([exe, "-version"], capture_output=True, text=True, timeout=20)
        return (p.stdout.splitlines() or ["?"])[0]
    except Exception as e:
        return f"<无法运行: {e}>"


def has_aac(exe):
    try:
        p = subprocess.run([exe, "-hide_banner", "-decoders"], capture_output=True, text=True, timeout=20)
        return bool(re.search(r"\bAAC\b", p.stdout + p.stderr))
    except Exception:
        return False


def find_ffmpeg_in(path):
    """Accept either an exe path or a directory containing it."""
    if os.path.isfile(path):
        return os.path.abspath(path)
    for name in ("ffmpeg.exe", "ffmpeg"):
        cand = os.path.join(os.path.abspath(path), name)
        if os.path.isfile(cand):
            return cand
    return None


def backup(path):
    if not os.path.isfile(path):
        return None
    bak = path + ".bak-" + now()
    shutil.copy2(path, bak)
    return bak


def find_torch_python():
    """Find an interpreter with torch (same logic as check_env.py)."""
    candidates = []
    try:
        p = subprocess.run(["py", "-0p"], capture_output=True, text=True, timeout=20)
        if p.returncode == 0:
            for line in (p.stdout + p.stderr).splitlines():
                parts = line.split()
                if parts and parts[-1].lower().endswith(".exe"):
                    candidates.append(parts[-1])
    except Exception:
        pass
    for c in (sys.executable, shutil.which("python"), shutil.which("python3")):
        if c:
            candidates.append(c)
    for pat in (
        os.path.expanduser(r"~\AppData\Local\Programs\Python\Python3*\python.exe"),
        r"C:\Users\*\AppData\Local\Programs\Python\Python3*\python.exe",
    ):
        candidates.extend(__import__("glob").glob(pat))
    code = "import importlib.util;print('OK' if importlib.util.find_spec('torch') else 'NO')"
    seen = set()
    for c in candidates:
        c = os.path.abspath(c)
        if c in seen or not os.path.isfile(c):
            continue
        seen.add(c)
        try:
            p = subprocess.run([c, "-c", code], capture_output=True, text=True, timeout=20)
            if p.returncode == 0 and "OK" in p.stdout:
                return c
        except Exception:
            pass
    return None


def whisper_models():
    """Read authoritative model URLs from whisper via a torch-capable interpreter."""
    m = load_manifest()
    py = find_torch_python()
    if not py:
        return {}
    code = (
        "import sys,json;"
        "sys.path[0:0]=sys.argv[2].split('|');"
        "import whisper;print('<<MODELS>>'+json.dumps(whisper._MODELS))"
    )
    try:
        p = subprocess.run(
            [py, "-c", code, "", m.get("pythonpath", "").replace(os.pathsep, "|")],
            capture_output=True, text=True, timeout=60,
        )
        for line in p.stdout.splitlines():
            if line.startswith("<<MODELS>>"):
                return json.loads(line[len("<<MODELS>>"):])
    except Exception:
        pass
    return {}


def online_ffmpeg_version():
    try:
        req = urllib.request.Request(GYAN_BUILDS_PAGE, headers={"User-Agent": "Mozilla/5.0"})
        html = urllib.request.urlopen(req, timeout=20).read().decode("utf-8", "ignore")
        hits = re.findall(r"ffmpeg-(\d+\.\d+(?:\.\d+)?)-essentials_build", html)
        return sorted(set(hits), key=lambda s: [int(x) for x in s.split(".")], reverse=True)[0] if hits else None
    except Exception:
        return None


def do_check(args):
    m = load_manifest()
    print("=== 当前 ASR 环境版本 ===")
    print(f"环境目录: {ENV_DIR}")
    print(f"建立时间: {m.get('created_at', '未记录')}")

    model = m.get("model_path", "")
    if model and os.path.isfile(model):
        st = os.path.getmtime(model)
        print(f"\n模型: {os.path.basename(model)}")
        print(f"  大小: {os.path.getsize(model) // (1024 * 1024)} MiB")
        print(f"  SHA256(前12): {sha256short(model)}")
        print(f"  更新时间: {dt.datetime.fromtimestamp(st).isoformat(timespec='seconds')}")
        print(f"  来源URL: {m.get('model_url', '未记录')}")
    else:
        print("\n模型: 缺失")

    fdir = m.get("ffmpeg_dir", "")
    exe = find_ffmpeg_in(fdir) if fdir else None
    if exe:
        print(f"\nffmpeg: {exe}")
        print(f"  版本: {ffmpeg_version(exe)}")
        print(f"  AAC 解码: {'支持' if has_aac(exe) else '不支持'}")
        print(f"  更新时间: {m.get('ffmpeg_updated', '未记录')}")
    else:
        print("\nffmpeg: 缺失")

    wdir = None
    for p in m.get("pythonpath", "").split(os.pathsep):
        cand = os.path.join(os.path.dirname(p), "whisper_pkg", "whisper")
        if os.path.isdir(cand):
            wdir = cand
            break
    print(f"\nWhisper 源码: {wdir or '缺失'}")

    if args.online:
        print("\n=== 在线检查 ===")
        v = online_ffmpeg_version()
        if v:
            # Compare against the version actually reported by the bundled exe,
            # not the manifest field (older envs may not have that field).
            cur_line = ffmpeg_version(exe) if exe else ""
            cur = None
            mv = re.search(r"ffmpeg version (\d+\.\d+(?:\.\d+)?)", cur_line)
            if mv:
                cur = mv.group(1)
            key = lambda s: tuple(int(x) for x in s.split("."))
            print(f"gyan.dev 最新 essentials 版本: {v}")
            print(f"本地实际版本: {cur or '无法解析'}")
            if cur is None:
                print("  -> 无法比较；请手动确认后更新")
            elif key(v) > key(cur):
                print(f"  -> 有新版本！可下载 gyan.dev essentials_build 后运行 --ffmpeg <新ffmpeg路径> 更新")
            elif key(v) == key(cur):
                print("  -> 已是最新")
            else:
                print("  -> 本地版本比官网列出的更新（可能是 nightly 或页面滞后）")
        else:
            print("在线检查失败（网络不可达或页面结构变化）；请手动看 https://www.gyan.dev/ffmpeg/builds/")
        print("\n注：Whisper 官方模型 URL 按内容哈希固定，不会变体更新。")
        print("    所谓模型升级 = 换更大/更新的模型，用 --model <名字> 切换。")


def do_ffmpeg(args):
    src = find_ffmpeg_in(args.ffmpeg)
    if not src:
        raise SystemExit(f"在 {args.ffmpeg} 没找到 ffmpeg.exe / ffmpeg")
    if not has_aac(src):
        raise SystemExit(f"{src} 不支持 AAC 解码，不能用；请下载完整版静态 ffmpeg")
    ver = ffmpeg_version(src)
    print(f"新 ffmpeg: {src}\n版本: {ver}")

    m = load_manifest()
    fdir = m.get("ffmpeg_dir") or os.path.join(ENV_DIR, "ffmpeg")
    os.makedirs(fdir, exist_ok=True)
    dst = os.path.join(fdir, "ffmpeg.exe" if src.lower().endswith(".exe") else "ffmpeg")
    bak = backup(dst)
    if bak:
        print(f"已备份旧版: {bak}")
    shutil.copy2(src, dst)
    m["ffmpeg_dir"] = fdir
    m["ffmpeg_version"] = ver
    m["ffmpeg_updated"] = dt.datetime.now().isoformat(timespec="seconds")
    save_manifest(m)
    print(f"已更新: {dst}")
    print(f"验证: {ffmpeg_version(dst)}")


def do_model(args):
    arg = args.model
    models = whisper_models()
    url = None
    name = None
    if arg in models:
        url = models[arg]
        name = arg
        print(f"使用 whisper 官方模型: {arg}\nURL: {url}")
    elif arg.startswith("http://") or arg.startswith("https://"):
        url = arg
        name = os.path.splitext(os.path.basename(arg))[0]
    elif os.path.isfile(arg):
        name = os.path.splitext(os.path.basename(arg))[0]
        print(f"使用本地模型文件: {arg}")
    else:
        known = ", ".join(sorted(models)) if models else "tiny, small, medium, large-v3, turbo"
        raise SystemExit(f"无法识别模型 {arg}\n可用模型名: {known}\n或传 URL / 本地 .pt 路径")

    m = load_manifest()
    old_path = m.get("model_path") or os.path.join(ENV_DIR, "models", "small.pt")
    os.makedirs(os.path.dirname(old_path), exist_ok=True)
    # Keep backups named after their model, so multiple models coexist as .bak files.
    bak = backup(old_path)
    if bak:
        print(f"已备份旧模型: {bak}")

    if os.path.isfile(arg):
        shutil.copy2(arg, old_path)
    else:
        print("下载模型中（可能几百 MB，请稍候）...")
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=900) as r, open(old_path, "wb") as f:
            shutil.copyfileobj(r, f)

    size = os.path.getsize(old_path)
    if size < 10 * 1024 * 1024:
        raise SystemExit(f"下载的文件过小 ({size} bytes)，可能损坏；可用 --rollback model 恢复")
    m["model_path"] = old_path
    m["model_name"] = name
    m["model_url"] = url or "(local file)"
    m["model_updated"] = dt.datetime.now().isoformat(timespec="seconds")
    save_manifest(m)
    print(f"已安装: {old_path} ({size // (1024 * 1024)} MiB, SHA256前12: {sha256short(old_path)})")
    print("提醒：transcribe.py 从清单读取 model_path，下次转录自动用新模型；")
    print("      换用大模型会明显变慢、显存占用更高。")


def do_whisper(args):
    m = load_manifest()
    site = m.get("pythonpath", "").split(os.pathsep)[0]
    wpkg = os.path.join(os.path.dirname(site), "whisper_pkg")
    target = os.path.join(wpkg, "whisper")
    if not os.path.isdir(target):
        raise SystemExit(f"没找到 Whisper 源码目录: {target}")
    bak = wpkg + ".bak-" + now()
    shutil.copytree(wpkg, bak)
    print(f"已备份旧源码: {bak}")
    print("下载 Whisper main.zip...")
    req = urllib.request.Request(WHISPER_ZIP, headers={"User-Agent": "Mozilla/5.0"})
    data = urllib.request.urlopen(req, timeout=300).read()
    import io
    import zipfile
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for name in z.namelist():
            if name.endswith("/"):
                continue
            rel = name[len("whisper-main/"):] if name.startswith("whisper-main/") else name
            out = os.path.join(wpkg, rel)
            os.makedirs(os.path.dirname(out), exist_ok=True)
            with open(out, "wb") as f:
                f.write(z.read(name))
    m["whisper_source_updated"] = dt.datetime.now().isoformat(timespec="seconds")
    save_manifest(m)
    print(f"已更新 Whisper 源码: {target}")


def do_rollback(args):
    m = load_manifest()
    part = args.rollback
    if part == "ffmpeg":
        path = m.get("ffmpeg_dir") or os.path.join(ENV_DIR, "ffmpeg")
        exe = find_ffmpeg_in(path)
        pattern = os.path.basename(exe) + ".bak-" if exe else "ffmpeg.exe.bak-"
    elif part == "model":
        exe = m.get("model_path")
        pattern = os.path.basename(exe) + ".bak-" if exe else "small.pt.bak-"
        path = os.path.dirname(exe) if exe else os.path.join(ENV_DIR, "models")
    elif part == "whisper":
        site = m.get("pythonpath", "").split(os.pathsep)[0]
        wpkg = os.path.join(os.path.dirname(site), "whisper_pkg")
        path = os.path.dirname(wpkg)
        pattern = "whisper_pkg.bak-"
    else:
        raise SystemExit("rollback 只支持: ffmpeg | model | whisper")
    cands = [os.path.join(path, n) for n in os.listdir(path) if n.startswith(pattern)]
    if not cands:
        raise SystemExit(f"没有找到 {part} 的备份（{pattern}*）")
    latest = max(cands, key=os.path.getmtime)
    print(f"回滚 {part}: {latest}")
    if part == "whisper":
        target = os.path.join(os.path.dirname(path), "whisper_pkg")
        shutil.rmtree(target, ignore_errors=True)
        shutil.copytree(latest, target)
        print(f"已恢复: {target}")
    else:
        target = os.path.join(path, pattern[:-1]) if part == "ffmpeg" else os.path.join(path, pattern.rstrip("-").rsplit(".bak-", 1)[0])
        if part == "ffmpeg":
            target = os.path.join(path, os.path.basename(latest).split(".bak-")[0])
        shutil.copy2(latest, target)
        print(f"已恢复: {target}")
        if part == "ffmpeg":
            print(f"验证: {ffmpeg_version(target)}")
        if part == "model":
            print(f"验证: {os.path.getsize(target) // (1024 * 1024)} MiB")


def main():
    ap = argparse.ArgumentParser(description="检查/更新 ASR 环境（模型、ffmpeg、Whisper 源码）")
    ap.add_argument("--check", action="store_true", help="显示当前版本（只读）")
    ap.add_argument("--online", action="store_true", help="配合 --check：联网查 gyan.dev 最新 ffmpeg 版本")
    ap.add_argument("--ffmpeg", help="用指定 ffmpeg.exe 或目录替换内置版本")
    ap.add_argument("--model", help="切换模型：whisper 模型名 / URL / 本地 .pt 路径")
    ap.add_argument("--whisper", action="store_true", help="重新下载 Whisper main 分支源码")
    ap.add_argument("--rollback", choices=["ffmpeg", "model", "whisper"], help="回滚到最近备份")
    args = ap.parse_args()

    if not any([args.check, args.ffmpeg, args.model, args.whisper, args.rollback]):
        ap.print_help()
        return
    if args.check:
        do_check(args)
    if args.ffmpeg:
        do_ffmpeg(args)
    if args.model:
        do_model(args)
    if args.whisper:
        do_whisper(args)
    if args.rollback:
        do_rollback(args)


if __name__ == "__main__":
    main()
