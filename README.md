# Knowledge Video Generator / AI 知识视频生成器

> 输入关键词，AI 自动输出完整视频
> Turn any keyword into a polished educational video using AI

给它一个主题（比如"锂电池"、"PCB"、"机器人"），AI 自动调研（概念，标的介绍）、写文案、生成画面、配旁白、加字幕，输出一套完整投资介绍视频。可以嵌在网页内部做智能投资介绍，以供投资新手自行了解新的领域，或方便产品经理为客户快速介绍新概念标的。

Given a topic (e.g. "lithium batteries", "PCB", "robots"), the AI automatically researches the concept and related stocks, writes narration scripts, generates visuals, adds voiceover and subtitles — producing a complete **investment introduction video**. The output can be embedded in web pages as an interactive investment explainer, helping investment newcomers understand new sectors, or enabling product managers to quickly introduce new concepts and targets to clients.

---

## 推荐用法：让 AI Agent 帮你跑

这个工具就是给 AI Agent 用的。你只需要做一次配置，以后每次只要对 Agent 说一句话：

> "帮我做一个关于锂电池的视频"

Agent 会自动完成所有事情：调研主题、写旁白文案、设计画面、调用 API 生成视频、拼接、烧字幕——全程不用你动手。

**支持的 Agent：** QoderWork、Claude、ChatGPT、Cursor、或任何能执行命令行的 AI 助手。

## Recommended: Let your AI Agent handle it

This tool is designed to be driven by any AI agent. You only need to do a one-time setup, then just tell your agent:

> "Use knowledge-video to generate a video about lithium batteries"

Your agent will read this README, research the topic, write the batch config, run the script, and deliver the final video — all automatically.

**Supported agents:** QoderWork, Claude, ChatGPT, Cursor, or any AI assistant that can execute CLI commands.

### 你只需要做一次的事

**第一步：装 Python 依赖**

打开命令行，输入：

```bash
pip install requests imageio-ffmpeg
```

**第二步：申请 API Key**

你需要火山引擎的 API Key（免费申请）：

1. 打开 [火山引擎方舟控制台](https://console.volcengine.com/ark)，注册登录
2. 开通 Seedance（视频）和 Seedream（图片）模型，获取 API Key（格式 `ark-xxxxxxxx`）
3. 如果要语音旁白：去 [openspeech 平台](https://openspeech.bytedance.com) 注册，获取 APPID 和 Token

**第三步：配置 Key**

在 `scripts/` 文件夹旁边创建 `config.json`：

```json
{
  "seedance_key": "ark-你的key",
  "seedream_key": "ark-你的key",
  "tts_appid": "你的APPID",
  "tts_token": "你的Token"
}
```

搞定。以后每次用都不用再配了。

### One-time setup

**Step 1: Install Python dependencies**

Open a terminal and run:

```bash
pip install requests imageio-ffmpeg
```

**Step 2: Get API Keys**

You need Volcano Engine API keys (free to apply):

1. Go to [Volcano Engine Ark Console](https://console.volcengine.com/ark), register and log in
2. Enable Seedance (video) and Seedream (image) models, get your API Key (format: `ark-xxxxxxxx`)
3. For voice narration: register at [openspeech platform](https://openspeech.bytedance.com) to get APPID and Token

**Step 3: Configure Keys**

Create a `config.json` next to `scripts/generate_video.py`:

```json
{
  "seedance_key": "ark-your-key",
  "seedream_key": "ark-your-key",
  "tts_appid": "your-appid",
  "tts_token": "your-token"
}
```

Done. No need to configure again.

### 怎么用

把本仓库的路径或文件给你的 Agent，告诉它：

> "用 knowledge-video 帮我生成一个关于 XX 的视频，用 Mode B 高清模式"

Agent 会读 README.md 里的使用说明，自动帮你写配置文件、调用脚本、生成视频。你等着收成品就行。

**给 Agent 的关键提示：**
- 脚本路径：`scripts/generate_video.py`
- 推荐参数：`--batch --image-first --concat --tts`
- Mode B 不需要 `--srt`，字幕从 `tts_text` 自动生成
- 记得加 `--tts`，不然视频没声音

### How to use

Point your agent at this repo and tell it:

> "Use knowledge-video to generate a video about XX, using Mode B high-quality mode"

Your agent will read the README, automatically write the config file, run the script, and generate the video. You just wait for the result.

**Key tips for your agent:**
- Script path: `scripts/generate_video.py`
- Recommended args: `--batch --image-first --concat --tts`
- Mode B doesn't need `--srt` — subtitles are auto-generated from `tts_text`
- Always use `--tts` — without it, the video has no voiceover

### 你能得到什么

Agent 跑完后，你会拿到一整套文件：

- 多段 AI 生成的视频片段（每段 5-15 秒）
- 拼接好的完整视频（带字幕 + 带语音旁白）
- 关键帧图片（高清模式）
- SRT 字幕文件
- TTS 旁白音频

所有文件放在一个文件夹里，拿来就能用。

### What you get

After the agent finishes, you'll get a complete set of files:

- Multiple AI-generated video segments (5-15s each)
- Final concatenated video (with subtitles + voiceover)
- Key-frame images (high-quality mode)
- SRT subtitle file
- TTS narration audio

All files in one folder, ready to use.

## 两种生成模式

| | Mode A: 文生视频 | Mode B: 图生视频（推荐） |
|---|---|---|
| 流程 | 文字 prompt → AI 直接生成视频 | 先生成关键帧图片 → 再动画化成视频 |
| 速度 | 快 | 稍慢 |
| 画质控制 | 一般 | 高（你可以精确控制每一帧画面） |
| 适合场景 | 快速出片 | 追求质量、需要画面精准匹配内容 |

Mode B 还有一个**音频驱动**特性：先生成语音旁白，根据语音时长自动决定每段视频的长度，保证画面和声音完美同步。

## Two Generation Modes

| | Mode A: Text-to-video | Mode B: Image-first (recommended) |
|---|---|---|
| Workflow | Text prompt → AI generates video directly | Generate key-frame images first → animate into video |
| Speed | Fast | Slightly slower |
| Quality control | Moderate | High (precise control over each frame) |
| Best for | Quick turnaround | High quality, precise visual matching |

Mode B also features an **audio-driven workflow**: TTS narration is generated first, video duration per scene is calculated from audio length, ensuring perfect audio-visual sync.

## 手动使用（不用 Agent）

如果你更喜欢自己操作，也可以直接用命令行跑：

### 最简用法：生成一段视频

```bash
python scripts/generate_video.py -p "锂电池工厂内部，冷蓝色工业照明" -o battery.mp4 -d 10 -r 9:16
```

### 完整用法：多段 + 旁白 + 字幕

**1. 准备一个配置文件 `batch_config.json`：**

```json
{
  "image_first": true,
  "style_prefix": "纪录片写实风格，自然光线，温暖色调，",
  "ratio": "9:16",
  "scenes": [
    {
      "scene_title": "概述",
      "tts_text": "你手里的手机，藏着一块巴掌大的绿色板子",
      "image_prompt": "微距特写，一块绿色PCB电路板平放在木桌上，板面布满金色线路...",
      "animation_prompt": "0-2s: 镜头从50cm处推进到30cm; 2-4s: 线路逐段亮起; 4-5s: 标签弹入"
    },
    {
      "scene_title": "上游材料",
      "tts_text": "PCB的核心材料叫覆铜板",
      "image_prompt": "微距特写，一卷铜色金属箔卷立在桌上，铜面有拉丝纹理...",
      "animation_prompt": "0-2s: 铜箔卷从右侧滚入中央; 2-4s: 镜头推进; 4-5s: 标签出现"
    }
  ]
}
```

**2. 运行：**

```bash
python scripts/generate_video.py \
  --batch batch_config.json \
  --image-first \
  --output-dir ./pcb_video \
  --prefix pcb \
  --concat \
  --tts
```

**3. 等它跑完。** 最终视频在 `./pcb_video/pcb_full.mp4`。

整个过程大概 3-10 分钟（取决于你有几个场景）。

## Manual Usage (without Agent)

If you prefer to run the script directly:

### Quick start

```bash
python scripts/generate_video.py -p "A close-up of a lithium battery factory, cold blue industrial lighting" -o battery.mp4 -d 10 -r 9:16
```

### Full usage: multi-segment + narration + subtitles

**1. Create a batch config `batch_config.json`:**

```json
{
  "image_first": true,
  "style_prefix": "Documentary style, warm tones, natural lighting, ",
  "ratio": "9:16",
  "scenes": [
    {
      "scene_title": "Overview",
      "tts_text": "The PCB inside your phone is a palm-sized green board",
      "image_prompt": "Macro shot, a green PCB circuit board lying flat on a wooden desk, covered with golden traces...",
      "animation_prompt": "0-2s: Camera pushes in from 50cm to 30cm; 2-4s: Traces light up one by one; 4-5s: Label pops in"
    },
    {
      "scene_title": "Upstream Materials",
      "tts_text": "The core material of PCB is copper-clad laminate",
      "image_prompt": "Macro shot, a roll of copper-colored metal foil standing on a desk, with brushed texture on the surface...",
      "animation_prompt": "0-2s: Copper foil roll rolls in from the right to center; 2-4s: Camera pushes in; 4-5s: Label appears"
    }
  ]
}
```

**2. Run:**

```bash
python scripts/generate_video.py \
  --batch batch_config.json \
  --image-first \
  --output-dir ./pcb_video \
  --prefix pcb \
  --concat \
  --tts
```

**3. Wait for it to finish.** Final video at `./pcb_video/pcb_full.mp4`.

Takes about 3-10 minutes depending on the number of scenes.

## 配合 QoderWork 使用

如果你用 [QoderWork](https://qoder.com) 桌面版，可以直接安装为 skill：

1. 下载 `knowledge-video.skill`
2. 拖进 QoderWork 窗口
3. 对 QoderWork 说"帮我做一个关于锂电池的视频"

就这样，剩下的它全包了。

## Using with QoderWork

If you use [QoderWork](https://qoder.com) desktop, install it as a skill:

1. Download `knowledge-video.skill`
2. Drag it into QoderWork
3. Tell QoderWork "make a video about lithium batteries"

That's it, QoderWork handles the rest.

## 常见问题

**Q: 没有 API Key 能用吗？**
A: 不能。需要火山引擎的 API Key，去控制台免费申请。

**Q: 视频没有声音？**
A: 你忘了加 `--tts` 参数，或者没配置 TTS 的 APPID 和 Token。

**Q: 字幕乱码？**
A: 确保你的 SRT 文件是 UTF-8 编码。Windows 用户注意不要用记事本编辑 SRT（会改编码），用 VS Code 或其他编辑器。

**Q: 生成的视频画质不好？**
A: 用 Mode B（`--image-first`）。Mode A 是文生视频，画质控制有限。Mode B 先生成高清图片再动画化，效果好很多。

**Q: 能生成英文视频吗？**
A: 可以，prompt 和 tts_text 写英文就行。但字幕烧录默认用微软雅黑字体，中文显示效果最好。

**Q: 视频太长/太短？**
A: 调整场景数量。每个场景 5-15 秒，10 个场景就是 50-150 秒。

**Q: 用哪个 Agent 最好？**
A: 都行。只要能读文件、执行命令行命令的 Agent 都能用。QoderWork 有专门的 skill 集成体验最好；Claude/ChatGPT/Cursor 读 README 也能跑。

## FAQ

**Q: Can I use it without API keys?**
A: No. You need Volcano Engine API keys, apply for free at the console.

**Q: The video has no sound?**
A: You forgot the `--tts` flag, or didn't configure TTS APPID and Token.

**Q: Subtitles are garbled?**
A: Make sure your SRT file is UTF-8 encoded. Windows users: don't use Notepad to edit SRT files (it changes encoding), use VS Code or another editor.

**Q: The video quality is not good?**
A: Use Mode B (`--image-first`). Mode A is text-to-video with limited quality control. Mode B generates HD images first then animates them — much better results.

**Q: Can I generate English videos?**
A: Yes, just write prompts and tts_text in English. However, subtitle burning uses Microsoft YaHei font by default, which is optimized for Chinese.

**Q: Video too long/short?**
A: Adjust the number of scenes. Each scene is 5-15 seconds, 10 scenes = 50-150 seconds.

**Q: Which Agent works best?**
A: Any agent that can read files and execute CLI commands works. QoderWork has the best experience with native skill integration; Claude/ChatGPT/Cursor can also run it by reading the README.

## 文件结构

```
knowledge-video/
  README.md              ← 你正在看的这个文件（中英双语）
  GITHUB_INTRO.md         ← 技术文档（所有 agent 通用）（英文版）
  knowledge-video.skill  ← QoderWork skill 安装包
  scripts/
    generate_video.py    ← 核心脚本（所有功能都在这里）
```

## File Structure

```
knowledge-video/
  README.md               ← This file (bilingual)
  GITHUB_INTRO.md        ← Technical docs (for all agents, English)
  knowledge-video.skill  ← QoderWork skill package
  scripts/
    generate_video.py    ← Core script (all functionality)
```

## 技术细节

- 视频生成：火山引擎 Doubao Seedance API
- 图片生成：火山引擎 Doubao Seedream API
- 语音合成：火山引擎 openspeech 异步 TTS
- 字幕烧录：ffmpeg drawtext（不用 libass，Windows 兼容性更好）
- 音频驱动：Mode B 先测语音时长，再决定视频时长，保证声画同步

## Technical Details

- Video generation: Volcano Engine Doubao Seedance API
- Image generation: Volcano Engine Doubao Seedream API
- Speech synthesis: Volcano Engine openspeech async TTS
- Subtitle burning: ffmpeg drawtext (not libass, better Windows compatibility)
- Audio-driven: Mode B measures audio duration first, then determines video duration for perfect sync

## License

MIT
