---
name: bilibili-video-notes
description: 把视频（B站 / 抖音 / YouTube / TikTok / 小红书 / 微博等 yt-dlp 支持的平台）整理成带时间点的结构化中文笔记。当用户给出视频链接并要求「整理视频内容」「总结这个视频」「把视频转成笔记/文字稿」时使用。开工第一步先跑环境预检（scripts/check_env.py），新设备缺 yt-dlp / ASR 环境 / ffmpeg / torch 时先提醒用户安装、得到同意再装。用 yt-dlp 统一获取：有字幕直接用字幕，无字幕拉音频走隔离 Whisper 转录，按章节整理；部分平台需浏览器 cookie。整理后清理临时文件；若文件夹里之前整理的文档超过 5 篇，必须提示并询问用户是否清理。不改用户全局 Python 环境。
agent_created: true
---

# Video Notes（多平台视频笔记）

## Overview

把任意主流平台的视频变成可检索的结构化笔记：B站、抖音、TikTok、YouTube、小红书、微博、AcFun、优酷……凡是 yt-dlp 支持的站点都能处理（用 `yt-dlp --list-extractors` 查完整清单）。

核心判断：**先看有没有现成字幕，没有就转录音频**——不要因为「视频没有字幕接口」就放弃，音频流是公开可取的。整理产物应包含真实台词里的观点、明确推荐和易错点，而不是凭标题和简介猜测。

## Workflow

### Step -1 · 环境预检（硬闸门，每次开工第一步）

**在拿元数据、下载音频之前，先跑环境检查**。新设备往往没装 ASR 环境和 ffmpeg，闷头干活会白下载音频、浪费时间。

```bash
python scripts/check_env.py
```

脚本只读，检查：技能脚本齐全、yt-dlp、有 torch 的 Python 与计算后端、`.asr_env` 清单、隔离依赖 `site/`、Whisper 源码、small 模型、ffmpeg（含 AAC）。最后一行输出 JSON，`ready: true` 且退出码 0 才算通过。

- **全部 OK** → 继续 Step 0。
- **有缺失** → **停下来，先提醒用户安装**，不要把活往下推：
  - 把 `[缺失]` 项和对应「修复」提示原样转述给用户；
  - 明确说「环境没装好，暂时没法转录；要我现在按提示装吗？」——**安装会下载约 600 MB（模型 462 MB + ffmpeg 84 MB + 依赖），必须先得到用户同意**；
  - 用户同意后按 Step 3 的 bootstrap 装好，重跑 `check_env.py` 确认 `ready: true` 再继续；用户不同意就停在这里，不要采集、不要下载音频。
- 只有字幕的视频用不到 ASR：若 Step 1 判定有现成字幕，可跳过 ASR 相关缺失项，直接走字幕路径——但预检仍要先跑，让用户心里有数。

### Step 0 · 统一获取：元数据 + 字幕判定 + 音频（yt-dlp）

**所有平台走同一个脚本**，不再为不同站点写不同 API 逻辑：

```bash
python scripts/video_fetch.py "<视频URL>" --out-dir <工作目录>
```

脚本内部：`yt-dlp --dump-single-json` 拿元数据（标题/时长/上传者/官方章节/字幕轨）→ 按中文优先选字幕（人工优于 AI）→ 有字幕就下载转成 `[mm:ss]` 纯文本、**跳过转录**；无字幕就 `yt-dlp -x` 拉最佳音频、用 ffmpeg 转 16 kHz 单声道 WAV → 交给 Step 4 转录。最后一行 stdout 输出 JSON，含 `route`（`subtitle` / `audio`）、`text` 或 `wav` 路径、`chapters`、`extractor`。stderr 有元数据摘要。

常用参数：

- `--prefer-lang "zh-Hans,zh-CN,zh,ai-zh,en"`——字幕语言优先级（默认已含中文）
- `--cookies-from-browser chrome`——**抖音、YouTube、B站 AI 字幕常需要**；先在浏览器打开一次目标站点生成反爬 cookie，再让脚本读
- `--cookies cookies.txt`——用导出的 Netscape cookie 文件
- `--force-audio`——强制走转录路线（比如想用自己更好的 ASR）
- `--flat-subs`——不要自动生成的 AI 字幕

**平台差异与常见问题**（已实测 B站/YouTube 可跑通、抖音需 cookie）：

| 平台 | 字幕 | 音频 | 注意 |
|---|---|---|---|
| B站 | 需登录 cookie 才有字幕/AI 字幕 | 匿名可取 | `bili_audio.py` 保留作匿名音频 fallback |
| YouTube | 人工+自动字幕都能取 | 可取 | 2025 后字幕可能需 PO Token；遇 `HTTP 403` 用 cookie 或更新 yt-dlp |
| 抖音 / TikTok | 基本没有公开字幕 | 可取但需 cookie | 报「Fresh cookies needed」时先在浏览器打开抖音，再 `--cookies-from-browser chrome`；没有字幕就走转录 |
| 小红书 / 微博 / AcFun 等 | 视平台而定 | 多数可取 | 统一走本脚本，先 `--dump-single-json` 试探 |

**若 yt-dlp 拿不到**（403/cookie/风控）：B站可退回专用脚本 `python scripts/bili_audio.py <BV号> --out-dir <工作目录>`（匿名 DASH 音频，不依赖字幕权限）；其他平台按报错提示加 cookie 或换 yt-dlp 版本。Playwright 自带 ffmpeg 是精简版解不了 AAC，剪映版是共享 DLL 依赖 1.7 GB，**都不要用**；只用 `.asr_env/ffmpeg/` 里的静态完整版。

**章节骨架**：优先用 `video_fetch.py` 返回的 `chapters`（yt-dlp 从平台读到）；为空时按转录内容里 UP 主口述的分节（如「第一类流程」）自行划分。

### Step 3 · 准备隔离 ASR 环境（一次性）

**优先复用技能目录里已持久化的环境**（2026-12-16 建好，约 555 MB）：

```
<技能目录>/.asr_env/
  ├── asr_env.json      # manifest：pythonpath / ffmpeg_dir / model_path / ytdlp_path
  ├── site/             # NumPy 1.26.4 / tiktoken / more_itertools
  ├── whisper_pkg/      # Whisper 源码（含 assets）
  ├── models/small.pt   # small 模型
  ├── ffmpeg/ffmpeg.exe # 静态版 ffmpeg 7.1.1（gyan.dev，可独立运行）
  └── yt-dlp/yt-dlp.exe # 多平台视频获取（2026.12.12 独立版，23 MB）
```

直接用它的 `asr_env.json`，**不要再下载**。只有当该目录不存在（新设备 / 用户同意重装）时才 bootstrap：

```bash
python scripts/bootstrap_asr.py --work-dir <技能目录>/.asr_env --ffmpeg-dir <ffmpeg所在目录> [--python <带torch的解释器>]
```

`--ffmpeg-dir` 传一个**完整版静态 ffmpeg** 的目录（Windows 用 gyan.dev 的 `ffmpeg-*-essentials_build/bin`，Linux/macOS 直接传 ffmpeg 所在目录或留空走 PATH）。`--python` 可选，指定那个装有 torch 的解释器；省略时脚本自动找，并按它的 Python 版本 / 平台（Windows / Linux / macOS / ARM）匹配 wheel，匹配不到就退回纯 Python wheel，不会因为不是 Windows+Py3.10 就装不上。脚本下载 NumPy 1.26.4 / tiktoken / more_itertools 到 `site/`，下载 Whisper 源码（含 assets）到 `whisper_pkg/`，下载 small 模型到 `models/`，下载 yt-dlp 独立版到 `yt-dlp/`，**并把 ffmpeg 复制到 `ffmpeg/`**，写出 `asr_env.json` 指向这五处。整包约 640 MB，耗时几分钟。yt-dlp 是官方 release 的单文件二进制（无需 Python/pip），偶尔失效就 `--update-to nightly` 或重跑 bootstrap。

**ffmpeg 必须完整版、静态构建**：`ffmpeg.exe` 84 MB 单文件、能独立运行、含 AAC 解码器（gyan.dev `--enable-static`）。剪映自带的是共享 DLL 构建、依赖 1.7 GB DLL，复制后报 `0xC0000135`，**不能用**。transcribe 时把 manifest 的 `ffmpeg_dir`（即 `.asr_env/ffmpeg/`）加进 PATH。新设备若本机没有完整版 ffmpeg，先让用户下载 gyan.dev essentials_build 或告诉我一个可用 ffmpeg 路径，再跑 bootstrap。

**为什么不用 pip、不用本机 FunASR**：本机 pip 可能损坏；torch 2.4 与 NumPy 2.x 不兼容；本地 SenseVoice 模型可能只输出空标签。这套隔离环境绕开全部三个问题，不碰全局 Python。

#### 不同显卡 / 无显卡的处理（重要）

脚本不假设一定有 NVIDIA 显卡。`check_env.py` 会探测真实计算后端并输出 `backend` / `device`（CUDA / ROCm / MPS / CPU），`transcribe.py` 据此自动选设备、并把 fp16 仅在 GPU 上打开——**CPU 上 fp16 会自动关掉**（Whisper 在 CPU 上用 fp16 会退化甚至报错）。转录命令加 `--device auto`（默认）即可，也能显式指定 `cpu` / `cuda:0` / `mps`。

| 硬件 | torch 安装 | 自动识别 | 说明 |
|---|---|---|---|
| NVIDIA GPU | `https://pytorch.org` 选 CUDA 版 | `CUDA (NVIDIA GPU)` | 最快，fp16 开启；4090 上 26 分钟音频约 2 分钟 |
| AMD GPU（Linux） | ROCm 版 `pip install torch --index-url https://download.pytorch.org/whl/rocm6.1` | `ROCm (AMD GPU)` | PyTorch 的 ROCm 构建把 GPU 映射成 `cuda` 别名，`cuda:0` 直接可用；RDNA2/RX6000 设 `HSA_OVERRIDE_GFX_VERSION=10.3.0`，RDNA3/RX7000 设 `11.0.0`；fp16 可开，个别算子报错就加 `--device cpu` |
| AMD GPU（Windows） | 大多数只能 CPU 版 | `CPU` | PyTorch 在 Windows 对 AMD GPU 无正式加速支持；走 CPU，慢但能用。想加速可用 whisper.cpp 的 Vulkan 版（另装，本技能不覆盖） |
| Apple Silicon（M 芯片） | macOS 版 torch（自带 MPS） | `MPS (Apple Silicon)` | 用 `mps` 设备，fp16 自动关闭；比 CPU 快 |
| 无显卡 / CPU only | CPU 版 `pip install torch --index-url https://download.pytorch.org/whl/cpu` | `CPU（无可用 GPU）` | 能用但慢：small 模型转录 8 分钟音频可能要几十分钟。建议 `--model` 换 tiny/base（更快、准确率低），或换有 GPU 的机器 |

**新装环境遇到"没有 torch / 没有 GPU"时怎么办**：

1. `check_env.py` 报「带 torch 的 Python」缺失 → 按上表装对应 torch，**不需要 GPU 也能完整跑通**，只是慢。
2. 报「计算后端 = CPU」不是错误，不阻塞；继续转录即可，但先提醒用户速度会慢很多，可换小模型。
3. 不要用 `faster-whisper` / CTranslate2 替代：它们只有 CUDA 支持，AMD / CPU 上直接不可用；本技能用的 openai-whisper + PyTorch 才能跨 NVIDIA / AMD / Apple / CPU。
4. wheel 匹配已平台无关：bootstrap 会读目标解释器的 ABI 自动选 wheel，Linux/macOS/ARM/非 3.10 都能装。CUDA/ROCm 版 torch 需用户自行安装（体积大、随平台差异大），bootstrap 不负责装 torch。

#### 环境更新（模型 / ffmpeg / Whisper 源码有更新时）

bootstrap 是「缺了才装」，**重跑不会更新已有文件**。要升级用 `scripts/update_env.py`：

```bash
python scripts/update_env.py --check            # 看当前版本（只读）
python scripts/update_env.py --check --online    # 顺带查 gyan.dev 最新 ffmpeg 版本
python scripts/update_env.py --ffmpeg <新ffmpeg.exe或目录>   # 换 ffmpeg
python scripts/update_env.py --model <模型名/URL/本地.pt>     # 换模型
python scripts/update_env.py --whisper                       # 重拉 Whisper main 源码
python scripts/update_env.py --rollback ffmpeg|model|whisper  # 回滚最近一次
```

三类「更新」的性质不同，别搞混：

- **ffmpeg**：真会更新。gyan.dev essentials_build 失效或想要新版时，下载静态版后 `--ffmpeg` 换入；脚本会校验 AAC 解码、备份旧版、更新清单。在线检查提示有新版本才需要动。
- **模型**：OpenAI 官方模型 URL 按内容哈希固定，**同一个名字的文件永远不会变**，所以 small.pt 不需要「更新」。想提升准确率是**换模型**（`--model large-v3` / `turbo` / `medium`，名字取自 whisper 的 `_MODELS`），代价是更慢、更吃显存；4090 可上 large-v3-turbo。换完 transcribe 自动用清单里的新 `model_path`。
- **Whisper 源码**：拉的是 `main` 分支，重拉即用新版；一般不用动，除非官方修了转录 bug。

依赖版本（NumPy 1.26.4 / tiktoken 0.14.0）硬编码在 `bootstrap_asr.py` 的 `PYTHON_URLS`，要升级就改那里的版本号后重建环境。**任何更新前先 `--check` 记录现状，更新后跑 `check_env.py` 确认仍 ready。** 更新会产生 `.bak-<时间戳>` 备份，出问题用 `--rollback` 恢复，确认没问题后可手动删备份省空间。

### Step 4 · 转录（仅当 Step 0 的 route = audio 时）

若 Step 0 走的是字幕路线，直接读 `text` 文件进 Step 5，**跳过本步**。只有无字幕、拿到 `wav` 时才转录：读 `asr_env.json` 拿到 `pythonpath`，用**有 torch 的那个 Python 解释器**加环境变量执行：

```bash
PYTHONPATH=<pythonpath> PATH=<ffmpeg_dir>:$PATH \
  <带torch的python> scripts/transcribe.py \
    --wav <wav路径> --model <models/small.pt> --out <输出目录> \
    --prompt "PVE 虚拟机 BIOS CPU 磁盘 网络 选项"
```

`--prompt` 传领域词能显著降低专有名词识别错误。速度随硬件差异很大：RTX 4090 上 26 分钟音频约 2 分钟，CPU only 可能慢几十倍（见上表）。输出 `transcript.txt`（`[mm:ss]` 时间戳）和 `segments.json`。

### Step 5 · 整理成笔记

读完整转录（可能几百到上千行，分段读完），按以下原则写：

1. **以官方章节为骨架**，把转录内容归到各选项卡/主题下。
2. **修正同音字/术语**：转录会把「虚拟机」听成「讯息机」、「i440FX」听成「S40FX」、「QEMU」听成「QE MOU」、「精简置备」听成「经检之位」。按上下文还原为官方术语。
3. **保留 UP 主的明确倾向**：如「一律选 Q35」「单机 CPU 选 host」这类原话里的推荐，是简介里没有的高价值信息。
4. **区分视频原话与外部补充**：只有视频讲了才写成「UP 主建议」；自己补的原理另标。
5. 输出两份产物：结构化笔记 `*-视频笔记.md` + 逐字转录 `*-逐字转录.txt`。

### Step 6 · 清理临时文件（整理完成后必做）

笔记和逐字转录写好后，**工作目录里会留下一堆中间产物，必须清掉**——下载的音频、字幕文件、转录中间文本、日志等。这些动辄几十 MB，留着没用。

```bash
python scripts/cleanup.py <工作目录>              # 清理
python scripts/cleanup.py <工作目录> --dry-run    # 先看会删什么（可选）
python scripts/cleanup.py <工作目录> --keep-wav   # 想留 WAV 再转录一次时用
```

脚本按**白名单**删除，只清它自己产生的中间文件：`.audio.m4s` / `.audio16k.wav` / `.audio.*`（下载的音频）、`subs.*.vtt|srt|json3|ttml`（字幕）、`transcript_from_subs.txt` / `transcript.txt` / `segments.json`（ASR 中间文本）、`.fetch.log`、`*.part|*.ytdl|*.frag`（未完成下载）。

**绝不删除**：`*-视频笔记.md`、`*-逐字转录.txt`（最终产物）、目录里其他无关文件；不递归进子目录；拒绝清理 `.asr_env/`（那是持久化环境）。若清理发生在入库之后，确保笔记正文已经写入笔记库再删。

### Step 7 · 可选入库

用户要求存进笔记库时，走 `notes-mcp` 技能；`kind` 用 `clip`，`source_url` 用原视频链接，正文里不要重复贴链接。分类按用户指定（没有就先建）。

### Step 8 · 历史文档巡检（每次使用本技能后必做）

每次整理完（Step 6 清理之后），检查当前工作目录里**之前整理的视频文档**是否超过 **5 篇**：

```bash
python scripts/history_check.py <工作目录> --current "<本次-视频笔记.md>" "<本次-逐字转录.txt>"
```

脚本只读，按 `*-视频笔记.md` / `*-逐字转录.txt` 成对计数（一个视频算一篇，`--current` 排除本次刚生成的文件），按时间从旧到新列出。

- **未超过 5 篇**（退出码 0）→ 不打扰用户，直接收尾。
- **超过 5 篇**（退出码 2）→ **必须停下来提示用户并询问**：把清单转述给用户，问「当前文件夹已有 N 篇之前整理的视频笔记，要不要清理掉其中一些？」——**不要自行删除**，也不要默认替用户保留或清空。
  - 用户点名要删哪些之后，只删点名的文件：
    ```bash
    python scripts/history_check.py <工作目录> --delete "<文件名>" ...
    ```
    脚本拒绝路径、拒绝非产物文件、不递归；也可以让用户自己去文件夹删。

## Resources

### scripts/
- `check_env.py`——**开工前必跑**：只读检查环境（脚本/yt-dlp/torch Python 与计算后端/ASR 环境/ffmpeg），缺失时给修复提示，退出码 1 表示未就绪。
- `video_fetch.py`——**多平台统一入口**：yt-dlp 拿元数据 + 字幕优先 + 音频兜底，输出 `[mm:ss]` 字幕文本或 16 kHz WAV。
- `cleanup.py`——**整理完成后必跑**：按白名单删中间文件（音频/字幕/ASR 中间文本/日志），保留最终产物与无关文件。
- `history_check.py`——**每次用完后必跑**：只读统计之前整理的文档；超过 5 篇时退出码 2，提示你停下来问用户是否清理；`--delete <文件名>` 仅删除用户点名的产物。
- `update_env.py`——环境更新：`--check` 看版本、`--ffmpeg`/`--model`/`--whisper` 定向更新、`--rollback` 回滚，更新自动备份。
- `bili_audio.py`——B站匿名音频 fallback（不依赖字幕权限，yt-dlp 受阻时用）。
- `bootstrap_asr.py`——搭建隔离环境（Whisper/ffmpeg/yt-dlp/依赖，绕过损坏的 pip 与 NumPy 冲突），产出 `asr_env.json`。
- `transcribe.py`——转录并输出带时间戳文本 + 片段 JSON（自动识别 NVIDIA/AMD/Apple/CPU）。

### references/
- `pitfalls.md`——本机环境踩坑记录：ffmpeg 选型、NumPy/torch 冲突、SenseVoice 空输出、pip 损坏。遇到环境报错先读它。
