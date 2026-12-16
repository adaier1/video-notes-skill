# 环境踩坑记录

以下都是在本机（Windows + Python 3.10 + torch 2.4+cu124 + RTX 4090）实际遇到并且已验证解法的问题。遇到同类报错先对照这里，避免重复排查。

## ffmpeg：Playwright 版解不了 AAC

- 现象：`ffmpeg -i audio.m4s` 报 `Invalid data found when processing input`。
- 原因：`<Playwright 目录>/ffmpeg-*/ffmpeg-win64.exe` 是精简构建，`--disable-everything`，只启用了 mjpeg/vp8，**没有 AAC 解码器**。
- 解法：找完整版 ffmpeg。本机可用的是剪映自带：`C:/Program Files/JianyingPro/<版本>/ffmpeg.exe`。`bili_audio.py` 会自动按候选路径搜索并用 `-decoders` 输出验证含 `aac`。
- 其他候选：Eagle 插件目录、`C:/ffmpeg/bin`、chocolatey。

## NumPy 与 torch 冲突

- 现象：`import torch` 时 `UserWarning: Failed to initialize NumPy: _ARRAY_API not found`；FunASR 里 `RuntimeError: Numpy is not available`。
- 原因：全局 NumPy 2.2.6，但 torch 2.4 是按 NumPy 1.x 编译的。
- 解法：隔离目录放 NumPy 1.26.4，用 `PYTHONPATH` 前置覆盖全局，`bootstrap_asr.py` 已自动处理。**不要降级全局 NumPy**，会破坏其他项目。

## pip 本身损坏

- 现象：`python -m pip list` / `pip install` 报 `ImportError: cannot import name 'SeparateBodyFileCache' from 'pip._vendor.cachecontrol.caches'`。
- 原因：pip 与内置 vendor 版本不匹配。
- 解法：完全绕开 pip——用 `urllib` 请求 PyPI JSON API（`https://pypi.org/pypi/<pkg>/<version>/json`）拿到 wheel 的 `url`，下载后用 `zipfile` 解压到隔离目录即可。`bootstrap_asr.py` 用的就是这个路径。

## SenseVoice / FunASR 只输出空标签

- 现象：模型能加载、能在 GPU 上跑，但转录结果恒为 `<|zh|><|NEUTRAL|><|Speech|><|withitn|>。`——CTC argmax 只产出几个特殊 token，没有文字。试过绝对路径、model id、显式绑 bpe、切 15 秒片段，均为空。
- 判断：本地缓存的 `iic/SenseVoiceSmall` 权重与 funasr 1.2.6 组合有问题，不是音频问题（音频 RMS -23 dB 正常）。
- 解法：**直接换 Whisper small 多语言模型**，中文效果足够好。不要在这上面继续耗时间。

## Whisper 源码必须带 assets

- 现象：`FileNotFoundError: ... whisper/assets/mel_filters.npz`。
- 原因：只下载了 `whisper/__init__.py` 等主文件，漏了 assets 目录（mel_filters.npz、gpt2.tiktoken、multilingual.tiktoken）。
- 解法：从 GitHub 下载整个 `main.zip`，按 `whisper-main/` 前缀剥离解压，保留完整 `whisper/` 树及其 assets。`bootstrap_asr.py` 已处理。

## Whisper 依赖 tiktoken / more_itertools

- 现象：`ImportError: No module named 'tiktoken'` / `more_itertools`。
- 解法：和 NumPy 一样，下载 wheel 解压到隔离目录。版本用 tiktoken 0.14.0（cp310 win_amd64）、more-itertools 11.2.1（py3-none-any）。

## Whisper 找 ffmpeg

- 现象：`FileNotFoundError: [WinError 2]` 来自 `whisper/audio.py` 的 `load_audio`， subprocess 调 ffmpeg。
- 解法：把完整版 ffmpeg 所在目录加到 `PATH` 再启动转录脚本。模型加载本身只要 `.pt` 路径正确，`device='cuda'` 即可。

## 音频本身

- B 站 DASH 音频是 13 MB 的 `.m4s`（26 分钟），转成 16 kHz 单声道 wav 约 49 MB。
- 模型用 `small.pt`（约 462 MB），`initial_prompt` 传领域词能明显减少专有名词错字。
- 转录后**必须按上下文修正同音字**，直接拿原文做笔记会充满「讯息机」「S40FX」这类错误。
