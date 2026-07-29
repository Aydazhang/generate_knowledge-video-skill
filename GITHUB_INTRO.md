# Knowledge Video Generator

Turn any keyword into a polished educational video using AI. Powered by Doubao Seedance (video) and Seedream (image) APIs, with optional TTS narration and burned-in Chinese subtitles.

Given a topic (e.g. "lithium batteries", "PCB", "robots"), the AI automatically researches the concept and related stocks, writes narration scripts, generates visuals, adds voiceover and subtitles — producing a complete **investment introduction video**.

The output can be embedded in web pages as an interactive investment explainer, helping investment newcomers understand new sectors, or enabling product managers to quickly introduce new concepts and targets to clients.

## What it does

You give it a topic (e.g. "lithium batteries", "PCB", "robots"), it:

1. Generates video segments via AI (text-to-video or image-first)
2. Concatenates them into one continuous video
3. Optionally adds TTS voiceover (female voice, Chinese)
4. Burns in Chinese subtitles
5. Outputs a final `.mp4` file

## Recommended: Let your AI agent handle it

This tool is designed to be driven by any AI agent (QoderWork, Claude, ChatGPT, Cursor, etc.). Just point your agent at this repo and say:

> "Use knowledge-video to generate a video about lithium batteries"

Your agent will read this README, research the topic, write the batch config, run the script, and deliver the final video — all automatically.

**What you need to do (one-time setup):**

1. Install Python dependencies: `pip install requests imageio-ffmpeg`
2. Configure API keys (see below)
3. Tell your agent to go

That's it. The agent handles everything else — topic research, prompt engineering, scene planning, subtitle timing, and video assembly.

**Tips for best results with agents:**

- Give the agent this repo's path or URL so it can read the README
- Mode B (image-first) produces much better visual quality — mention it if you want higher quality
- The agent will automatically write `batch_config.json` with scene prompts, TTS narration, and animation instructions
- For industry/investment topics, the agent can research real company data and include it in the video

### API Key Setup (required)

Create a `config.json` next to `scripts/generate_video.py`:

```json
{
  "seedance_key": "ark-your-seedance-key",
  "seedream_key": "ark-your-seedream-key",
  "tts_appid": "your-tts-appid",
  "tts_token": "your-tts-token"
}
```

Or use environment variables (higher priority):

```bash
export SEEDANCE_API_KEY="ark-xxx"
export SEEDREAM_API_KEY="ark-xxx"
export TTS_APPID="xxx"
export TTS_ACCESS_TOKEN="xxx"
```

**Where to get API keys:**

| Service | Purpose | Where |
|---------|---------|-------|
| Seedance | Video generation | [Volcano Engine Ark Console](https://console.volcengine.com/ark) |
| Seedream | Image generation (Mode B) | Same as above |
| Volcano TTS | Voice narration (optional) | [openspeech platform](https://openspeech.bytedance.com) |

If no keys are configured, the script will prompt interactively on first run and save them to `config.json`.

## Manual usage (CLI)

If you prefer to run the script directly without an agent:

**Single video (text-to-video):**

```bash
python scripts/generate_video.py \
  --prompt "A close-up of a lithium battery factory, cold blue industrial lighting" \
  --output battery.mp4 \
  --duration 10 \
  --ratio 9:16
```

**Batch multi-segment with TTS narration:**

```bash
python scripts/generate_video.py \
  --batch batch_config.json \
  --image-first \
  --output-dir ./my_video \
  --prefix battery \
  --concat \
  --tts
```

## Two generation modes

### Mode A: Text-to-video (default)

Direct prompt-to-video. Faster, but less visual control.

Each segment is a 5/10/15s clip generated from a text prompt. Multiple segments are concatenated.

### Mode B: Image-first (recommended)

Generate key-frame images first (Seedream), then animate them into video clips (Seedance img2vid). Higher quality, more control over each frame.

In Mode B with `--tts`, the script uses an **audio-driven workflow**:
1. Generate TTS narration for each scene first
2. Measure each scene's audio duration
3. Calculate video duration per scene (5/10/15s, rounded up from audio length)
4. Generate images and animate them
5. Auto-generate SRT subtitles from audio timeline

This means you don't need to prepare an SRT file for Mode B — just provide `tts_text` per scene in the batch config.

## CLI reference

```
python scripts/generate_video.py [OPTIONS]

Required (one of):
  --prompt, -p TEXT         Visual description for single video
  --batch, -b FILE          JSON file with batch config

Output:
  --output, -o PATH         Output file (default: knowledge_video.mp4)
  --output-dir DIR          Output directory for batch segments
  --prefix TEXT             Filename prefix (default: seg)

Video settings:
  --duration, -d SECS       Per-segment duration: 5/10/15 (default: 10)
  --ratio, -r RATIO         Aspect ratio: 16:9, 9:16, 1:1 (default: 16:9)
  --image-first             Use Mode B (Seedream images -> Seedance video)
  --style-prefix TEXT       Style prefix for all prompts (visual consistency)

Subtitles & audio:
  --srt, -s FILE            SRT subtitle file (burned into video)
  --tts                     Generate TTS narration and merge into video
  --no-audio                Disable video audio

Other:
  --concat                  Concatenate all segments into one video
  --task-id, -t ID          Resume polling for existing task
  --json                    Output result as JSON
  --quiet, -q               Minimal output
```

## Batch config format

### Mode A (text-to-video)

```json
{
  "prompts": [
    "Segment 1 visual description...",
    "Segment 2 visual description..."
  ],
  "duration": 15,
  "ratio": "9:16",
  "style_prefix": ""
}
```

### Mode B (image-first, audio-driven)

```json
{
  "image_first": true,
  "style_prefix": "Documentary style, warm tones, natural lighting, ",
  "ratio": "9:16",
  "scenes": [
    {
      "scene_title": "Overview",
      "tts_text": "Narration text for this scene, spoken by TTS",
      "image_prompt": "Visual description of the key-frame image",
      "animation_prompt": "0-2s: First action; 2-4s: Second action; 4-5s: Final frame"
    },
    {
      "scene_title": "Upstream",
      "tts_text": "The core material is copper foil...",
      "image_prompt": "Close-up of a copper foil roll...",
      "animation_prompt": "0-2s: Camera pushes in; 2-4s: Light reflects off surface; 4-5s: Label appears"
    }
  ]
}
```

**Key fields per scene (Mode B):**

| Field | Required | Description |
|-------|----------|-------------|
| `scene_title` | No | Label for the scene (for your reference) |
| `tts_text` | Yes (if `--tts`) | Narration text, spoken by TTS voice. Also drives video duration. |
| `image_prompt` | Yes | Visual description for Seedream image generation |
| `animation_prompt` | Yes | Motion description for Seedance img2vid (use timeline format) |

## Output files

After generation, the output directory contains:

- `{prefix}_1.mp4`, `{prefix}_2.mp4`, ... — Individual segment videos
- `{prefix}_full.mp4` — Final concatenated video (with subtitles + TTS if requested)
- `{prefix}_frame_1.png`, ... — Key-frame images (Mode B only)
- `subtitles.srt` — SRT subtitle file
- `{prefix}_narration.mp3` — TTS narration audio (if `--tts`)
- `batch_config.json` — The config used for generation (you should create this)

## For QoderWork users

### Install as skill

1. Download `knowledge-video.skill`
2. Drag it into QoderWork, or use the skill installer
3. Done — just tell QoderWork "make a video about X"

### Manual install

Copy the `knowledge-video/` folder to:
- Windows: `%USERPROFILE%\.qoderworkcn\skills\knowledge-video\`
- macOS: `~/.qoderworkcn/skills/knowledge-video/`

## Agent integration notes

This tool is designed to be CLI-driven, making it easy for any AI agent to use. The script outputs progress to stdout and supports `--json` for structured output.

**Agent workflow:**

1. Research the topic and write narration text
2. Create a `batch_config.json` with scene prompts and `tts_text`
3. Run the script with `--batch --image-first --concat --tts`
4. The final video is at `{output-dir}/{prefix}_full.mp4`

**Key points for agents:**

- Always use `--tts` for narration videos — without it, the video has no voiceover
- For Mode B, you don't need `--srt` — subtitles are auto-generated from `tts_text`
- Use `--quiet` to reduce log noise, or redirect stdout to a log file
- Mode B (image-first) produces much better results than Mode A

## Tips

- **Mode B is better** — image-first gives you much more visual control
- **Style prefix matters** — define one for consistent look across all scenes
- **Video duration is flexible** — use as many segments/scenes as needed
- **Batch mode is parallel** — all segments generate concurrently via API
- **ffmpeg is required** for subtitle burning and audio merging
- **TTS adds narration** — without `--tts`, the video has no voiceover
- **First run prompts for keys** — saved to `config.json` for future use

## Requirements

- Python 3.8+
- `requests` (`pip install requests`)
- `ffmpeg` (via `imageio-ffmpeg` or system install)
- Volcano Engine API keys (Seedance + Seedream, TTS optional)

## License

MIT
