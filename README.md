# video-notes-skill

把视频整理成带时间点的结构化中文笔记——**支持多平台**：B站、抖音、TikTok、YouTube、小红书、微博、AcFun、优酷等（凡是 yt-dlp 支持的站点）。

给一个视频链接：先用 yt-dlp 探测——有字幕就直接下载转成带 `[mm:ss]` 的纯文本，跳过转录；没有字幕就拉取最佳音频、用隔离的 Whisper 环境转录，再按章节整理。**不改动全局 Python 环境。**

## 一键安装（复制这段发给你的 agent）

把下面这段直接复制发给你的 agent，它会照着 `INSTALL.md` 完成下载、复制与校验：

```text
请按这个说明，为我安装 video-notes-skill 技能：
https://raw.githubusercontent.com/adaier1/video-notes-skill/main/INSTALL.md
```

Copy the prompt below and send it to your Agent to perform automated installation:

```text
Please install the video-notes-skill skill following this guide:
https://raw.githubusercontent.com/adaier1/video-notes-skill/main/INSTALL.md
```

## 包含什么

- `INSTALL.md` — 给 agent 看的安装说明（确定技能目录 → 下载 → 校验 → 环境预检 → 按需 bootstrap）
- `SKILL.md` — 完整工作流（环境预检 → 统一获取 → 字幕判定/转录 → 整理 → 清理临时文件 → 可选入库 → 历史文档巡检）
- `scripts/check_env.py` — 开工前只读预检（脚本/yt-dlp/torch 与计算后端/ASR 环境/ffmpeg）
- `scripts/video_fetch.py` — 多平台统一入口：yt-dlp 拿元数据 + 字幕优先 + 音频兜底
- `scripts/bootstrap_asr.py` — 搭建隔离环境（NumPy 1.26.4 / tiktoken / Whisper small / ffmpeg / yt-dlp）
- `scripts/transcribe.py` — 转录，输出带 `[mm:ss]` 的文本 + 片段 JSON（自动识别 NVIDIA/AMD/Apple/CPU）
- `scripts/update_env.py` — 查看版本 / 换 ffmpeg / 换模型 / 回滚
- `scripts/bili_audio.py` — B站匿名音频 fallback（yt-dlp 受阻时用）
- `scripts/cleanup.py` — 整理完成后按白名单清理中间文件（音频/字幕/转录中间文本/日志），保留最终产物
- `scripts/history_check.py` — 每次用完后检查文件夹里之前整理的文档；超过 5 篇时提示用户并询问是否清理（只读统计，`--delete` 仅删除用户点名的文件）
- `references/pitfalls.md` — 环境踩坑记录（ffmpeg 选型、NumPy/torch 冲突等）

## 快速开始

1. 先跑预检：`python scripts/check_env.py`
2. 若提示缺失，装环境：`python scripts/bootstrap_asr.py --work-dir <技能目录>/.asr_env --ffmpeg-dir <完整版 ffmpeg 所在目录>`
   - ffmpeg 必须是**完整版静态构建**（如 gyan.dev essentials_build，`--enable-static`，含 AAC 解码器）；剪映自带的共享 DLL 版不能用。
   - torch 按硬件自行安装：NVIDIA 用 CUDA 版、AMD(Linux) 用 ROCm 版、无 GPU 用 CPU 版；CPU 也能跑通，只是慢。
3. 再跑一次预检确认 `ready: true`，然后处理任意视频：
   ```bash
   python scripts/video_fetch.py "<视频URL>" --out-dir <工作目录>
   # 抖音/YouTube/B站字幕常需 cookie：
   python scripts/video_fetch.py "<URL>" --out-dir <dir> --cookies-from-browser chrome
   ```

`.asr_env/`（模型约 462 MB + ffmpeg 84 MB + yt-dlp 23 MB + 依赖）由 bootstrap 在本地生成，**不入库**，首次使用需联网下载约 640 MB。

## 平台注意

- **抖音 / TikTok**：基本没有公开字幕，需先在浏览器打开一次站点生成反爬 cookie 再取音频，之后走 Whisper 转录。
- **YouTube**：人工+自动字幕都能取；2025 年后字幕偶发需要 PO Token/cookie，遇 403 更新 yt-dlp 或加 cookie。
- **B站**：匿名可取音频；字幕和 AI 字幕需登录 cookie。

## 产物

- `*-视频笔记.md` — 结构化笔记（按官方章节或 UP 主口述的分节组织，修正同音字/术语，保留 UP 主明确倾向）
- `*-逐字转录.txt` — 带时间戳的原始转录

MIT License。
