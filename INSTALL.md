# video-notes-skill 安装说明（给 agent 看的）

这份文档写给 agent：用户把本文件（或它的链接）交给你，照做即可装完。下载、复制、校验由你自动完成；**唯一需要用户参与的是大文件下载前征得同意**（ASR 环境约 640 MB；PyTorch 视硬件另计）。

- 目标：把 `video-notes-skill`（视频 → 结构化中文笔记）装成这台机器上可复用的技能。
- 技能标识：`name: bilibili-video-notes`（`SKILL.md` frontmatter），技能目录建议同名 `bilibili-video-notes`。
- 源仓库：`https://github.com/adaier1/video-notes-skill`（public，main 分支）。
- Raw 基址：`https://raw.githubusercontent.com/adaier1/video-notes-skill/main`

## 0. 装了什么

源码共 12 个文件（`.gitignore` 可选；`INSTALL.md` 装完可留可删）：

```
SKILL.md                       工作流：环境预检 → 获取 → 字幕/转录 → 整理 → 清理 → 巡检
INSTALL.md                     本文件
README.md                      仓库说明
.gitignore                     忽略 .asr_env/ 模型/音频中间产物（可选）
references/
  pitfalls.md                  环境踩坑记录（ffmpeg 选型、NumPy/torch 冲突等）
scripts/
  check_env.py                 开工前只读预检
  video_fetch.py               多平台统一入口（yt-dlp：字幕优先 + 音频兜底）
  bootstrap_asr.py             搭建隔离 ASR 环境（含 ffmpeg、yt-dlp）
  update_env.py                环境版本查看 / 换 ffmpeg / 换模型 / 回滚
  bili_audio.py                B站匿名音频 fallback
  transcribe.py                Whisper 转录（自动识别 NVIDIA/AMD/Apple/CPU）
  cleanup.py                   整理完成后按白名单清理中间文件
  history_check.py             历史文档超 5 篇时提醒询问用户
```

**不包含** `.asr_env/`（Whisper 模型约 462 MB + ffmpeg 84 MB + yt-dlp 23 MB + 依赖，约 640 MB）——它由 bootstrap 在本机生成，不入库。

## 1. 装到哪

技能 =「一个含 `SKILL.md` 的目录 + 同级 `references/`、`scripts/`」。目录内部结构固定，父目录按运行环境选：

| 运行环境 | 用户级（所有项目可用，推荐） | 项目级（只在该仓库会话生效） |
| --- | --- | --- |
| WorkBuddy | `~/.workbuddy/skills/bilibili-video-notes/` | `<仓库>/.workbuddy/skills/bilibili-video-notes/` |
| Claude Code | `~/.claude/skills/bilibili-video-notes/` | `<仓库>/.claude/skills/bilibili-video-notes/` |
| 其他支持 skills 的 agent | 它文档里的 skills 目录 + `/bilibili-video-notes/` | 其项目级目录 + `/bilibili-video-notes/` |

- Windows 下 `~` = `C:\Users\<用户名>`（PowerShell 用 `$env:USERPROFILE`）。
- 下文命令里的 `DEST` 是占位符，替换成你选定的目录。

## 2. 看是否已装

```bash
DEST=~/.workbuddy/skills/bilibili-video-notes   # ← 改成第 1 步选定目录
ls "$DEST/SKILL.md"
```

PowerShell：`Test-Path (Join-Path $dest 'SKILL.md')`。

- **已存在**：先问用户「覆盖更新 / 跳过」。覆盖前**先备份整个目录**，不要直接删（用户可能在里面改过内容）：

  ```bash
  mv "$DEST" "$DEST.bak-$(date +%Y%m%d-%H%M%S)"
  ```

- **不存在**：直接装。

## 3. 下载

### bash / Git Bash

```bash
BASE=https://raw.githubusercontent.com/adaier1/video-notes-skill/main
DEST=~/.workbuddy/skills/bilibili-video-notes      # ← 改成第 1 步选定目录

FILES="SKILL.md INSTALL.md README.md .gitignore \
references/pitfalls.md \
scripts/check_env.py scripts/video_fetch.py scripts/bootstrap_asr.py \
scripts/update_env.py scripts/bili_audio.py scripts/transcribe.py \
scripts/cleanup.py scripts/history_check.py"

fail=0
for f in $FILES; do
  mkdir -p "$DEST/$(dirname "$f")"
  if curl -fsSL "$BASE/$f" -o "$DEST/$f"; then
    echo "  OK  $f"
  else
    echo "  FAIL $f"; fail=1
  fi
done
echo "fail=$fail"
```

### PowerShell

```powershell
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$base = 'https://raw.githubusercontent.com/adaier1/video-notes-skill/main'
$dest = Join-Path $env:USERPROFILE '.workbuddy\skills\bilibili-video-notes'  # ← 改成第 1 步选定目录
$files = @(
  'SKILL.md', 'INSTALL.md', 'README.md', '.gitignore',
  'references/pitfalls.md',
  'scripts/check_env.py', 'scripts/video_fetch.py', 'scripts/bootstrap_asr.py',
  'scripts/update_env.py', 'scripts/bili_audio.py', 'scripts/transcribe.py',
  'scripts/cleanup.py', 'scripts/history_check.py'
)
$fail = 0
foreach ($f in $files) {
  $out = Join-Path $dest $f
  New-Item -ItemType Directory -Force -Path (Split-Path $out) | Out-Null
  try {
    Invoke-WebRequest -Uri "$base/$f" -OutFile $out -UseBasicParsing
    Write-Host "  OK  $f"
  } catch {
    Write-Host "  FAIL $f : $($_.Exception.Message)"; $fail = 1
  }
}
Write-Host "fail=$fail"
```

### 备选：git clone

```bash
git clone --depth 1 https://github.com/adaier1/video-notes-skill.git "$DEST"
```

## 4. 校验文件

```bash
ls "$DEST/SKILL.md" "$DEST/references/pitfalls.md" "$DEST/scripts"/*.py
# 期望：1 个 SKILL.md + pitfalls.md + 8 个脚本
python -m py_compile "$DEST/scripts"/*.py && echo "语法 OK"
```

## 5. 环境预检（必跑）

```bash
python "$DEST/scripts/check_env.py"
```

最后一行是 JSON，`ready: true` 且退出码 0 才算装好。它逐项检查：技能脚本齐全、yt-dlp、带 torch 的 Python 与计算后端、`.asr_env` 清单、隔离依赖 `site/`、Whisper 源码、small 模型、ffmpeg（含 AAC）。

**有缺失时：先停下来告诉用户缺哪些、修复提示是什么，并征得同意再下载**——首次补齐约需下载 **640 MB**（模型 462 MB + ffmpeg 84 MB + yt-dlp 23 MB + 依赖），PyTorch 另计。未经同意不要下载。

### 5.1 补齐 ASR 环境

```bash
python "$DEST/scripts/bootstrap_asr.py" --work-dir "$DEST/.asr_env" --ffmpeg-dir <完整版 ffmpeg 所在目录>
```

- `--ffmpeg-dir` 必须指向**完整版静态 ffmpeg**（Windows 用 gyan.dev `ffmpeg-*-essentials_build/bin`，单个 `ffmpeg.exe` 可独立运行、含 AAC 解码器）。**不要用剪映自带的共享 DLL 版**（复制出来报 `0xC0000135`），也不要用 Playwright 精简版（无 AAC 解码器）。
- 本机没有完整版 ffmpeg：先请用户到 https://www.gyan.dev/ffmpeg/builds/ 下载 `essentials_build` 并解压，再传其 `bin` 目录。
- 若本机有多个 Python：加 `--python <带 torch 的解释器>`，bootstrap 会按该解释器的版本/平台自动选 wheel（Windows / Linux / macOS / ARM 均可）。
- 脚本会下载：NumPy 1.26.4 / tiktoken 0.14.0 / more-itertools 11.2.1 到 `site/`、Whisper 源码（含 assets）到 `whisper_pkg/`、`small.pt` 到 `models/`、yt-dlp 独立版到 `yt-dlp/`、复制 ffmpeg 到 `ffmpeg/`，并写出 `asr_env.json`。

### 5.2 安装 PyTorch（按硬件，bootstrap 不负责）

| 硬件 | 安装方式 | check_env 预期后端 |
| --- | --- | --- |
| NVIDIA GPU | 从 https://pytorch.org 选对应 CUDA 版 | `CUDA (NVIDIA GPU)` |
| AMD GPU（Linux） | `pip install torch --index-url https://download.pytorch.org/whl/rocm6.1` | `ROCm (AMD GPU)`（仍以 `cuda:0` 设备名暴露） |
| AMD GPU（Windows） | 装 CPU 版（PyTorch 在 Windows 对 AMD 无正式加速） | `CPU（无可用 GPU）` |
| Apple Silicon | macOS 版 torch（默认带 MPS） | `MPS (Apple Silicon)` |
| 无独立显卡 | `pip install torch --index-url https://download.pytorch.org/whl/cpu` | `CPU（无可用 GPU）` |

CPU 能完整跑通，只是转录慢很多：预检到 CPU 后端不是错误，但请提前告知用户，建议用 `tiny`/`base` 模型或换有 GPU 的机器。不要改用 `faster-whisper` / CTranslate2（仅支持 CUDA）。

## 6. 复检与完成

```bash
python "$DEST/scripts/check_env.py"
```

看到 `ready: true` 即安装完成。告诉用户：技能 `bilibili-video-notes` 已安装，可以直接发视频链接开始整理；首次运行仍会走 `check_env.py` 预检。之后如需更新 ffmpeg / 换模型：

```bash
python "$DEST/scripts/update_env.py" --check            # 看当前版本
python "$DEST/scripts/update_env.py" --check --online    # 对比 gyan.dev 最新 ffmpeg
python "$DEST/scripts/update_env.py" --ffmpeg <新 ffmpeg 路径>
python "$DEST/scripts/update_env.py" --model <模型名>
python "$DEST/scripts/update_env.py" --rollback ffmpeg|model|whisper
```

## 7. 注意

- 不改用户全局 Python 环境：依赖全部放在 `$DEST/.asr_env/`，通过 `PYTHONPATH` 注入。
- 遇到环境报错先读 `references/pitfalls.md`（ffmpeg 选型、NumPy/torch 冲突、pip 损坏、Whisper assets 缺失等）。
- 只有在用户同意后才执行任何超过 100 MB 的下载。
