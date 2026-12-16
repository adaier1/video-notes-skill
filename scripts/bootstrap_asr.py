#!/usr/bin/env python3
"""Bootstrap an isolated Whisper ASR environment without touching global Python.

Why this exists (hard-won on Windows / Python 3.10):
  * Global pip may be broken -> download wheels from PyPI JSON API and unzip.
  * torch 2.4 was built against NumPy 1.x -> force NumPy 1.26.4 in a local dir.
  * OpenAI Whisper source zip ships assets (mel_filters.npz, tiktoken files)
    that must sit next to the package -> extract the whole whisper/ tree.
  * Running whisper needs ffmpeg on PATH for audio loading.

Usage:
    python bootstrap_asr.py --work-dir <dir> [--ffmpeg-dir <dir>]
Prints a JSON manifest with PYTHONPATH entries and ffmpeg dir to stdout.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import urllib.request
import zipfile

PYTHON_URLS = {
    "numpy": "https://pypi.org/pypi/numpy/1.26.4/json",
    "tiktoken": "https://pypi.org/pypi/tiktoken/0.14.0/json",
    "more_itertools": "https://pypi.org/pypi/more-itertools/11.2.1/json",
}
WHISPER_ZIP = "https://github.com/openai/whisper/archive/refs/heads/main.zip"
SMALL_MODEL = (
    "https://openaipublic.azureedge.net/main/whisper/models/"
    "9ecf779972d90ba49c06d968637d720dd632c55bbf19d441fb42bf17a411e794/small.pt"
)
TINY_MODEL = (
    "https://openaipublic.azureedge.net/main/whisper/models/"
    "65147644a518d12f04e32d6f3b26facc3f8dd46e5390956a9424a650c0ce22b9/tiny.pt"
)


def fetch_bytes(url, timeout=300):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def detect_abi(python):
    """Ask the target interpreter for its wheel ABI and platform tag.

    Returns (cpXY, platform_tag), e.g. ('cp310', 'win_amd64') on Windows x64
    or ('cp311', 'manylinux_2_17_x86_64') on Linux. Falls back to this host.
    """
    code = (
        "import sys,sysconfig,json;"
        "print('<<ABI>>'+json.dumps({"
        "'py':'cp%d%d' % sys.version_info[:2],"
        "'plat':sysconfig.get_platform().replace('-','_').replace('.','_')}))"
    )
    try:
        p = subprocess.run([python, "-c", code], capture_output=True, text=True, timeout=30)
        for line in p.stdout.splitlines():
            if line.startswith("<<ABI>>"):
                d = json.loads(line[len("<<ABI>>"):])
                plat = d["plat"]
                if plat.startswith("win"):
                    plat = "win_amd64" if "64" in plat or "amd64" in plat else "win32"
                return d["py"], plat
    except Exception:
        pass
    return "cp310", ("win_amd64" if os.name == "nt" else "manylinux_2_17_x86_64")


def pick_wheel(meta, target_py="cp310", platform="win_amd64"):
    """Pick a wheel URL from PyPI JSON; prefer exact ABI, then pure Python.

    NumPy/tiktoken ship platform wheels; more-itertools is pure Python. When no
    ABI-specific wheel is available the pure wheel still works, so installers
    on Linux / macOS / ARM / other Python versions do not hard-fail.
    """
    urls = meta.get("urls", [])

    def abi_match(fn):
        if not fn.endswith(".whl") or target_py not in fn:
            return False
        if platform in fn:
            return True
        # Linux wheels carry manylinux/musllinux tags, not "linux_x86_64".
        if platform.startswith("linux_"):
            arch = platform.split("_", 1)[1]
            return ("manylinux" in fn or "musllinux" in fn) and arch in fn
        # macOS wheels use tags like macosx_10_9_x86_64 / macosx_11_0_arm64.
        if platform.startswith("macosx_"):
            return "macosx_" in fn and platform.rsplit("_", 1)[-1] in fn
        return False

    for u in urls:
        fn = u["filename"]
        if abi_match(fn):
            return u["url"], f"{target_py}/{platform}"
    # Platform-agnostic fallback: manylinux / macosx / any ABI-tagged wheels.
    for u in urls:
        fn = u["filename"]
        if fn.endswith(".whl") and ("py3-none-any" in fn or "-any.whl" in fn):
            return u["url"], "pure-python"
    raise RuntimeError(
        f"no usable wheel for {target_py}/{platform}; "
        "check that the Python version has wheels for this platform"
    )


def unzip_to(data, dest, strip_prefix=""):
    import io
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for name in z.namelist():
            if name.endswith("/"):
                continue
            rel = name[len(strip_prefix):] if strip_prefix and name.startswith(strip_prefix) else name
            out = os.path.join(dest, rel)
            os.makedirs(os.path.dirname(out), exist_ok=True)
            with open(out, "wb") as f:
                f.write(z.read(name))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work-dir", required=True)
    ap.add_argument("--ffmpeg-dir", default="", help="directory containing ffmpeg.exe, added to PATH")
    ap.add_argument("--model", choices=["small", "tiny"], default="small")
    ap.add_argument("--python", default="",
                    help="interpreter that has torch; wheels are matched to its ABI. "
                         "Auto-detected if omitted.")
    args = ap.parse_args()

    wd = os.path.abspath(args.work_dir)
    deps = os.path.join(wd, "site")
    whisper_pkg = os.path.join(wd, "whisper_pkg")
    models = os.path.join(wd, "models")
    for d in (deps, whisper_pkg, models):
        os.makedirs(d, exist_ok=True)

    # Match wheels to the interpreter that will actually run torch (may differ
    # from the one running this script, and may be Linux/ARM/other Python ver).
    target_py = sys.executable
    if args.python:
        target_py = args.python
    else:
        try:
            import shutil as _sh
            for cand in [sys.executable, _sh.which("python"), _sh.which("python3")]:
                if not cand:
                    continue
                chk = subprocess.run(
                    [cand, "-c", "import importlib.util;assert importlib.util.find_spec('torch')"],
                    capture_output=True, timeout=20,
                )
                if chk.returncode == 0:
                    target_py = cand
                    break
        except Exception:
            pass
    abi, plat = detect_abi(target_py)
    print(f"[0/4] target interpreter: {target_py} ({abi}/{plat})", file=sys.stderr)

    print("[1/4] downloading wheels (NumPy 1.26.4 / tiktoken / more_itertools)", file=sys.stderr)
    for name, url in PYTHON_URLS.items():
        meta = json.loads(fetch_bytes(url).decode("utf-8"))
        wheel_url, tag = pick_wheel(meta, abi, plat)
        data = fetch_bytes(wheel_url, timeout=180)
        unzip_to(data, deps)
        print(f"  {name}: {len(data) // 1024} KiB ({tag})", file=sys.stderr)

    print("[2/4] downloading Whisper source (with assets)", file=sys.stderr)
    unzip_to(fetch_bytes(WHISPER_ZIP), whisper_pkg, strip_prefix="whisper-main/")
    # whisper-main/whisper/... -> whisper_pkg/whisper/... ; assets are inside.

    print(f"[3/4] downloading Whisper {args.model} model", file=sys.stderr)
    model_url = SMALL_MODEL if args.model == "small" else TINY_MODEL
    model_path = os.path.join(models, f"{args.model}.pt")
    if not os.path.exists(model_path) or os.path.getsize(model_path) < 1024 * 1024:
        data = fetch_bytes(model_url, timeout=600)
        with open(model_path, "wb") as f:
            f.write(data)
    print(f"  model: {os.path.getsize(model_path) // (1024 * 1024)} MiB", file=sys.stderr)

    print("[3.5/5] downloading yt-dlp (multi-platform fetcher)", file=sys.stderr)
    # yt-dlp standalone binary: no dependencies, handles B站/抖音/YouTube/etc.
    ytdir = os.path.join(wd, "yt-dlp")
    os.makedirs(ytdir, exist_ok=True)
    is_win = os.name == "nt"
    yt_name = "yt-dlp.exe" if is_win else "yt-dlp"
    yt_path = os.path.join(ytdir, yt_name)
    if not os.path.isfile(yt_path) or os.path.getsize(yt_path) < 1024 * 1024:
        yt_url = ("https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp.exe"
                  if is_win else
                  "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp")
        try:
            data = fetch_bytes(yt_url, timeout=300)
            with open(yt_path, "wb") as f:
                f.write(data)
            if not is_win:
                os.chmod(yt_path, 0o755)
            print(f"  yt-dlp: {len(data) // 1024} KiB", file=sys.stderr)
        except Exception as e:
            print(f"  WARNING: yt-dlp download failed: {e} (可从 releases 页手动下载)", file=sys.stderr)
    else:
        print("  yt-dlp: already present, skipped", file=sys.stderr)

    print("[4/4] bundling ffmpeg + writing manifest", file=sys.stderr)
    # Bundle a full (static) ffmpeg into the env so it is self-contained.
    # Prefer the explicit --ffmpeg-dir; otherwise copy from PATH.
    bundled_ffmpeg_dir = os.path.join(wd, "ffmpeg")
    os.makedirs(bundled_ffmpeg_dir, exist_ok=True)
    src_ffmpeg = None
    if args.ffmpeg_dir:
        for name in ("ffmpeg.exe", "ffmpeg"):
            cand = os.path.join(os.path.abspath(args.ffmpeg_dir), name)
            if os.path.isfile(cand):
                src_ffmpeg = cand
                break
    if not src_ffmpeg:
        src_ffmpeg = shutil.which("ffmpeg")
    if src_ffmpeg:
        dst = os.path.join(
            bundled_ffmpeg_dir, "ffmpeg.exe" if src_ffmpeg.lower().endswith(".exe") else "ffmpeg"
        )
        if not os.path.isfile(dst):
            shutil.copy2(src_ffmpeg, dst)
        print(f"  ffmpeg: {dst}", file=sys.stderr)
    else:
        print("  WARNING: no ffmpeg found to bundle; manifest will keep ffmpeg_dir empty",
              file=sys.stderr)

    ffmpeg_dir_for_manifest = (
        bundled_ffmpeg_dir if src_ffmpeg else (os.path.abspath(args.ffmpeg_dir) if args.ffmpeg_dir else "")
    )
    import datetime as _dt
    try:
        _ffver = subprocess.run(
            [os.path.join(bundled_ffmpeg_dir, "ffmpeg.exe"), "-version"],
            capture_output=True, text=True, timeout=20,
        ).stdout.splitlines()[0]
    except Exception:
        _ffver = ""
    manifest = {
        "ytdlp_path": yt_path if os.path.isfile(yt_path) else "",
        "pythonpath": os.pathsep.join([deps, whisper_pkg]),
        "ffmpeg_dir": ffmpeg_dir_for_manifest,
        "ffmpeg_version": _ffver,
        "ffmpeg_updated": _dt.datetime.now().isoformat(timespec="seconds"),
        "model_path": model_path,
        "model_name": args.model,
        "model_url": model_url,
        "model_updated": _dt.datetime.now().isoformat(timespec="seconds"),
        "created_at": _dt.datetime.now().isoformat(timespec="seconds"),
        "work_dir": wd,
    }
    path = os.path.join(wd, "asr_env.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    print(json.dumps(manifest, ensure_ascii=False))


if __name__ == "__main__":
    main()
