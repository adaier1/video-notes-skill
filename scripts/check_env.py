#!/usr/bin/env python3
"""Preflight check for bilibili-video-notes ASR environment.

Read-only: never installs or downloads anything. Reports what is present /
missing, with concrete fix hints, and exits 1 if anything is missing.

Usage:
    python scripts/check_env.py

Exit codes:
    0 = all prerequisites ready
    1 = one or more prerequisites missing (see the FIX lines)
"""
import glob
import json
import os
import shutil
import subprocess
import sys

SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASR_DIR = os.path.join(SKILL_DIR, ".asr_env")
MANIFEST = os.path.join(ASR_DIR, "asr_env.json")


def probe(python, code, timeout=30):
    """Run a tiny probe in another interpreter; return (ok, stdout, stderr)."""
    try:
        p = subprocess.run(
            [python, "-c", code], capture_output=True, text=True, timeout=timeout
        )
        return p.returncode == 0, p.stdout.strip(), p.stderr.strip()
    except Exception as e:
        return False, "", str(e)


def find_torch_python():
    """Find an interpreter that has torch installed. Returns (path, ver) or None."""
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
        r"D:\app\miniconda3\envs\*\python.exe",
    ):
        candidates.extend(glob.glob(pat))

    code = (
        "import importlib.util,sys;"
        "print(sys.version.split()[0]);"
        "print('TORCH_OK' if importlib.util.find_spec('torch') else 'NO_TORCH')"
    )
    seen = set()
    for c in candidates:
        c = os.path.abspath(c)
        if c in seen or not os.path.isfile(c):
            continue
        seen.add(c)
        ok, out, _ = probe(c, code)
        if ok and "TORCH_OK" in out:
            lines = out.splitlines()
            return c, (lines[0] if lines else "?")
    return None


def load_manifest():
    if not os.path.isfile(MANIFEST):
        return None
    try:
        with open(MANIFEST, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def detect_backend(python, pythonpath):
    """Ask the torch-capable interpreter what compute backend it actually has.

    Works for NVIDIA CUDA, AMD ROCm (exposed via the cuda alias), Apple MPS,
    and CPU-only builds. Returns (label, device, detail).
    """
    code = (
        "import sys,json;"
        "sys.path[0:0]=sys.argv[1].split('|');"
        "import torch;"
        "d={'cuda':bool(torch.cuda.is_available()),"
        "   'hip':bool(getattr(torch.version,'hip',None)),"
        "   'name':(torch.cuda.get_device_name(0) if torch.cuda.is_available() else ''),"
        "   'mps':bool(getattr(torch.backends,'mps',None) and torch.backends.mps.is_available()),"
        "   'ver':torch.__version__};"
        "print('<<GPU>>'+json.dumps(d))"
    )
    try:
        p = subprocess.run(
            [python, "-c", code, pythonpath.replace(os.pathsep, "|")],
            capture_output=True, text=True, timeout=60,
        )
        for line in p.stdout.splitlines():
            if line.startswith("<<GPU>>"):
                d = json.loads(line[len("<<GPU>>"):])
                if d["cuda"]:
                    label = "ROCm (AMD GPU)" if d["hip"] else "CUDA (NVIDIA GPU)"
                    return label, "cuda:0", (d["name"] + " · " if d["name"] else "") + f"torch {d['ver']}"
                if d["mps"]:
                    return "MPS (Apple Silicon)", "mps", f"torch {d['ver']}"
                return "CPU（无可用 GPU）", "cpu", (
                    f"torch {d['ver']} · 转录会较慢，建议 tiny/base 模型或改换 GPU"
                )
    except Exception:
        pass
    return "未知", "?", "无法探测计算后端"


def main():
    results = []

    def add(name, ok, detail, fix=None):
        results.append({"name": name, "ok": bool(ok), "detail": detail, "fix": fix})

    # 1. scripts themselves
    required_scripts = ["bili_audio.py", "bootstrap_asr.py", "transcribe.py",
                        "video_fetch.py", "update_env.py", "cleanup.py",
                        "history_check.py"]
    missing_scripts = [
        s for s in required_scripts
        if not os.path.isfile(os.path.join(SKILL_DIR, "scripts", s))
    ]
    add(
        "技能脚本",
        not missing_scripts,
        "齐全" if not missing_scripts else "缺失: " + ", ".join(missing_scripts),
        "技能包不完整，请重新安装 bilibili-video-notes 技能",
    )

    # 1b. yt-dlp (multi-platform fetcher)
    ytdlp = None
    for c in (os.path.join(ASR_DIR, "yt-dlp", "yt-dlp.exe"),
              os.path.join(ASR_DIR, "yt-dlp", "yt-dlp"),
              shutil.which("yt-dlp"), shutil.which("yt-dlp.exe")):
        if c and os.path.isfile(c):
            ytdlp = c
            break
    yver = ""
    if ytdlp:
        try:
            yver = subprocess.run([ytdlp, "--version"], capture_output=True,
                                  text=True, timeout=20).stdout.strip()
        except Exception:
            pass
    add(
        "yt-dlp（多平台视频获取）",
        ytdlp is not None,
        f"{ytdlp} (v{yver})" if ytdlp else "未找到（B站之外平台必需）",
        "运行 python scripts/bootstrap_asr.py 会自动下载；或手动下载 yt-dlp "
        "独立版放到 .asr_env/yt-dlp/，见 https://github.com/yt-dlp/yt-dlp/releases",
    )

    # 2. interpreter with torch
    tp = find_torch_python()
    add(
        "带 torch 的 Python",
        tp is not None,
        f"{tp[0]} (Python {tp[1]})" if tp else "未找到任何装有 torch 的解释器",
        "安装 Python 3.10 + PyTorch：NVIDIA 从 https://pytorch.org 选 CUDA 版；"
        "AMD 在 Linux 选 ROCm 版（pip install torch --index-url "
        "https://download.pytorch.org/whl/rocm6.1）；无 GPU 或有 torch 的解释器"
        "路径告诉我，装 CPU 版即可（pip install torch --index-url "
        "https://download.pytorch.org/whl/cpu），转录会慢但能用",
    )

    # 2b. compute backend (CUDA / ROCm / MPS / CPU) -- optional, never blocks
    backend_label, backend_dev, backend_detail = "未知", "?", "未探测"
    if tp:
        backend_label, backend_dev, backend_detail = detect_backend(tp[0], "")
        add(
            "计算后端",
            True,
            f"{backend_label} (device={backend_dev}) · {backend_detail}",
        )

    # 3. ASR environment components
    m = load_manifest()
    add(
        "环境清单 asr_env.json",
        m is not None,
        "存在" if m else "缺失或无法解析: " + MANIFEST,
        "运行 python scripts/bootstrap_asr.py --work-dir <技能目录>/.asr_env "
        "--ffmpeg-dir <ffmpeg 所在目录>",
    )

    if m:
        pythonpath = m.get("pythonpath", "")
        site_dirs = [p for p in pythonpath.split(os.pathsep) if p]
        site_ok = all(os.path.isdir(p) for p in site_dirs) and bool(site_dirs)
        add(
            "隔离依赖 site/",
            site_ok,
            ", ".join(site_dirs) if site_dirs else "pythonpath 为空",
            "重新运行 bootstrap_asr.py 补齐 NumPy/tiktoken/more_itertools",
        )

        wpkg = None
        for p in site_dirs:
            cand = os.path.join(os.path.dirname(p), "whisper_pkg", "whisper")
            if os.path.isdir(cand):
                wpkg = cand
                break
        add(
            "Whisper 源码 whisper_pkg/",
            wpkg is not None,
            wpkg or "未找到 whisper_pkg/whisper（含 assets）",
            "重新运行 bootstrap_asr.py（需下载 Whisper 源码并保留 assets）",
        )

        model = m.get("model_path", "")
        size = os.path.getsize(model) if model and os.path.isfile(model) else 0
        model_ok = size > 100 * 1024 * 1024
        add(
            "Whisper small 模型",
            model_ok,
            f"{model} ({size // (1024 * 1024)} MiB)" if size else "缺失或过小: " + (model or "未配置"),
            "重新运行 bootstrap_asr.py 下载 small.pt（约 462 MiB）",
        )

        ffmpeg_dir = m.get("ffmpeg_dir", "")
        ffmpeg_candidates = (
            [os.path.join(ffmpeg_dir, x) for x in ("ffmpeg.exe", "ffmpeg")]
            if ffmpeg_dir else []
        )
        ffmpeg_candidates += [shutil.which("ffmpeg") or ""]
        found_ffmpeg = next((p for p in ffmpeg_candidates if p and os.path.isfile(p)), None)
        add(
            "ffmpeg（含 AAC 解码）",
            found_ffmpeg is not None,
            found_ffmpeg or "未在 manifest 指定目录或 PATH 中找到 ffmpeg",
            "安装完整版 ffmpeg（如 gyan.dev essentials_build 静态版），"
            "放进 .asr_env/ffmpeg/ 或用 --ffmpeg 指定；不要用剪映的共享 DLL 版",
        )
    else:
        for name in ("隔离依赖 site/", "Whisper 源码 whisper_pkg/",
                     "Whisper small 模型", "ffmpeg（含 AAC 解码）"):
            add(name, False, "随环境清单一起缺失", "先运行 bootstrap_asr.py 搭建环境")

    # report
    print("=== bilibili-video-notes 环境检查 ===")
    print(f"技能目录: {SKILL_DIR}")
    print()
    for r in results:
        mark = "[OK]   " if r["ok"] else "[缺失] "
        print(f"{mark}{r['name']}: {r['detail']}")
        if not r["ok"] and r["fix"]:
            print(f"         修复: {r['fix']}")

    missing = [r for r in results if not r["ok"]]
    print()
    if not missing:
        print("结论: 环境齐全，可以直接走转录流程。")
    else:
        print(f"结论: 缺失 {len(missing)} 项，先按上面的修复提示装好再继续。")
        print("      未装之前不要下载音频、不要开始转录。")
    print(json.dumps({
        "ready": not missing,
        "missing": [r["name"] for r in missing],
        "torch_python": tp[0] if tp else None,
        "backend": backend_label,
        "device": backend_dev,
        "asr_dir": ASR_DIR,
    }, ensure_ascii=False))

    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
