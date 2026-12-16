#!/usr/bin/env python3
"""Transcribe a 16 kHz WAV with an isolated Whisper environment.

Must be launched by the host with PYTHONPATH/PATH set from asr_env.json, e.g.:
  PYTHONPATH=<manifest.pythonpath> PATH=<manifest.ffmpeg_dir>:$PATH \
    <python> transcribe.py --wav <wav> --model <model.pt> --out <dir>

Because the isolated NumPy/tiktoken must shadow global ones, this script is
intentionally run in the SAME interpreter that has torch, with env overrides.
Outputs: <out>/transcript.txt (with [mm:ss]) and <out>/segments.json.
"""
import argparse
import json
import os
import sys
import time


def fmt_ts(sec):
    sec = int(sec)
    return f"{sec // 60:02d}:{sec % 60:02d}"


def pick_device(torch, requested="auto"):
    """Pick a device across NVIDIA CUDA / AMD ROCm / Apple MPS / CPU-only.

    AMD ROCm builds of PyTorch expose the GPU through the *cuda* alias, so
    torch.cuda.is_available() is True there too -- no AMD-specific branch is
    needed. MPS is Apple Silicon. Falls back to CPU when no accelerator exists.
    Returns (device_string, backend_label, gpu_name_or_empty).
    """
    if requested != "auto":
        return requested, requested, ""

    if torch.cuda.is_available():
        try:
            name = torch.cuda.get_device_name(0)
        except Exception:
            name = ""
        # ROCm masquerades as CUDA; distinguish it by the reported driver/runtime.
        try:
            is_rocm = torch.version.hip is not None
        except Exception:
            is_rocm = False
        label = "ROCm(AMD)" if is_rocm else "CUDA(NVIDIA)"
        return "cuda:0", label, name

    mps = getattr(torch.backends, "mps", None)
    if mps is not None and mps.is_available():
        return "mps", "MPS(Apple)", ""

    return "cpu", "CPU", ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--wav", required=True)
    ap.add_argument("--model", required=True, help="path to small.pt / tiny.pt")
    ap.add_argument("--out", required=True, help="output directory")
    ap.add_argument("--language", default="zh")
    ap.add_argument("--prompt", default="", help="domain hint, e.g. PVE 虚拟机 BIOS CPU")
    ap.add_argument("--fp16", action="store_true", default=True)
    ap.add_argument("--device", default="auto",
                    help="auto | cpu | cuda[:0] | mps. auto detects NVIDIA/AMD/Apple/CPU")
    args = ap.parse_args()

    import torch
    import whisper

    device, backend, gpu_name = pick_device(torch, args.device)
    # fp16 is safe on CUDA/ROCm GPU; CPU has no fp16 and MPS is unreliable with
    # whisper's fp16 path, so keep fp32 there.
    use_fp16 = args.fp16 and device.startswith("cuda")
    detail = f" ({gpu_name})" if gpu_name else ""
    print(f"[transcribe] backend={backend} device={device}{detail} fp16={use_fp16}",
          file=sys.stderr)
    if device == "cpu":
        print("[transcribe] 警告: 未检测到可用 GPU，正在用 CPU 转录，速度会比 GPU 慢很多"
              "（small 模型可能每层数十秒）。长视频可考虑 tiny 模型或换用 update_env.py --model 切换。",
              file=sys.stderr)

    t0 = time.time()
    model = whisper.load_model(args.model, device=device)
    kwargs = dict(
        language=args.language,
        fp16=use_fp16,
        verbose=False,
    )
    if args.prompt:
        kwargs["initial_prompt"] = args.prompt
    result = whisper.transcribe(model, args.wav, **kwargs)
    print(f"[transcribe] done in {time.time() - t0:.1f}s", file=sys.stderr)

    os.makedirs(args.out, exist_ok=True)
    seg_path = os.path.join(args.out, "segments.json")
    txt_path = os.path.join(args.out, "transcript.txt")
    segments = result.get("segments", [])
    with open(seg_path, "w", encoding="utf-8") as f:
        json.dump(segments, f, ensure_ascii=False, indent=1)
    with open(txt_path, "w", encoding="utf-8") as f:
        for s in segments:
            f.write(f"[{fmt_ts(s['start'])}] {s['text'].strip()}\n")
    print(json.dumps({
        "segments": len(segments),
        "txt": txt_path,
        "json": seg_path,
        "preview": result.get("text", "")[:600],
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
