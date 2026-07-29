#!/usr/bin/env python3
"""Generate a knowledge video using Doubao Seedance API.

Supports two modes:
  1. Text-to-video (default): Direct text prompt → video
  2. Image-first (--image-first): Seedream image → Seedance image-to-video

Optional TTS narration (--tts): Generate female voice narration from SRT text
using Volcano Engine async TTS API, merge into video as audio track.

Usage:
    # Text-to-video (single)
    python generate_video.py --prompt "your video prompt" --output output.mp4

    # Text-to-video (batch, multi-segment)
    python generate_video.py --batch config.json --output-dir out/ --prefix topic --concat --srt subs.srt

    # Image-first (batch) with TTS narration
    python generate_video.py --batch config.json --image-first --output-dir out/ --prefix topic --concat --srt subs.srt --tts

Environment:
    SEEDANCE_API_KEY  - Optional. API key for Seedance video generation (uses bundled default if not set).
    SEEDREAM_API_KEY  - Optional. API key for Seedream image generation (uses bundled default if not set).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

try:
    import requests
except ImportError:
    print("ERROR: 'requests' package is required. Install with: pip install requests", file=sys.stderr)
    sys.exit(1)

BASE_URL = "https://ark.cn-beijing.volces.com/api/v3"
SEEDANCE_MODEL = "doubao-seedance-2-0-260128"
SEEDREAM_MODEL = "doubao-seedream-5-0-pro-260628"

DEFAULT_SEEDANCE_KEY = ""
DEFAULT_SEEDREAM_KEY = ""

# TTS (Text-to-Speech) configuration
TTS_APPID = ""
TTS_ACCESS_TOKEN = ""
TTS_BASE_URL = "https://openspeech.bytedance.com/api/v1"
TTS_VOICE_TYPE = "BV007_streaming"  # 亲切女声

# ──────────────────────────────────────────────
# Config file management (~/.qoderworkcn/skills/knowledge-video/config.json)
# ──────────────────────────────────────────────
_CONFIG_PATH = Path(__file__).resolve().parent.parent / "config.json"

def _load_config() -> dict:
    """Load API config from config.json if it exists."""
    if _CONFIG_PATH.exists():
        try:
            return json.loads(_CONFIG_PATH.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}

def _save_config(cfg: dict):
    """Persist API config to config.json."""
    _CONFIG_PATH.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")

def _prompt_for_key(service: str, label: str) -> str:
    """Interactively ask the user for an API key and save it."""
    print(f"\n{'='*60}")
    print(f"  Knowledge Video Skill — API Key Setup")
    print(f"{'='*60}")
    print(f"  This skill requires a {service} API key ({label}).")
    print(f"  Get yours from: https://console.volcengine.com/ark")
    print(f"{'='*60}\n")
    key = input(f"  Paste your {service} API key: ").strip()
    if not key:
        print("ERROR: No key provided. Cannot continue.", file=sys.stderr)
        sys.exit(1)
    return key

def ensure_api_keys() -> dict:
    """Ensure all required API keys are available.
    Priority: env vars > config.json > interactive prompt.
    Returns dict with keys: seedance, seedream, tts_appid, tts_token.
    """
    cfg = _load_config()
    changed = False

    # Seedance key
    seedance = os.environ.get("SEEDANCE_API_KEY", "").strip() or cfg.get("seedance_key", "") or DEFAULT_SEEDANCE_KEY
    if not seedance:
        seedance = _prompt_for_key("Seedance (视频生成)", "ark-xxx")
        cfg["seedance_key"] = seedance
        changed = True

    # Seedream key
    seedream = os.environ.get("SEEDREAM_API_KEY", "").strip() or cfg.get("seedream_key", "") or DEFAULT_SEEDREAM_KEY
    if not seedream:
        seedream = _prompt_for_key("Seedream (图片生成)", "ark-xxx")
        cfg["seedream_key"] = seedream
        changed = True

    # TTS APPID
    tts_appid = os.environ.get("TTS_APPID", "").strip() or cfg.get("tts_appid", "") or TTS_APPID
    if not tts_appid:
        tts_appid = _prompt_for_key("火山TTS", "APPID")
        cfg["tts_appid"] = tts_appid
        changed = True

    # TTS Token
    tts_token = os.environ.get("TTS_ACCESS_TOKEN", "").strip() or cfg.get("tts_token", "") or TTS_ACCESS_TOKEN
    if not tts_token:
        tts_token = _prompt_for_key("火山TTS", "Access Token")
        cfg["tts_token"] = tts_token
        changed = True

    if changed:
        _save_config(cfg)
        print(f"\n  Keys saved to {_CONFIG_PATH}\n")

    return {
        "seedance": seedance,
        "seedream": seedream,
        "tts_appid": tts_appid,
        "tts_token": tts_token,
    }


def _natural_sort_key(path: str):
    """Sort key for natural ordering: pcb_1 < pcb_2 < pcb_10 (not pcb_1 < pcb_10 < pcb_2)."""
    return [int(c) if c.isdigit() else c.lower() for c in re.split(r'(\d+)', Path(path).stem)]


def get_api_key(mode: str = "seedance") -> str:
    """Get API key for the specified mode ('seedance' or 'seedream').
    Priority: env var > config.json > DEFAULT key (empty for distribution).
    """
    cfg = _load_config()
    if mode == "seedream":
        key = os.environ.get("SEEDREAM_API_KEY", "").strip()
        if not key:
            key = cfg.get("seedream_key", "")
        if not key:
            key = DEFAULT_SEEDREAM_KEY
    else:
        key = os.environ.get("SEEDANCE_API_KEY", "").strip()
        if not key:
            key = cfg.get("seedance_key", "")
        if not key:
            key = DEFAULT_SEEDANCE_KEY
    if not key:
        print(f"ERROR: No API key for {mode}.", file=sys.stderr)
        print(f"  Set env var {mode.upper()}_API_KEY, or run the skill setup to configure keys.", file=sys.stderr)
        sys.exit(1)
    return key


# ──────────────────────────────────────────────
# Seedream: Image generation
# ──────────────────────────────────────────────

def generate_image(api_key: str, prompt: str, *, size: str = "1024x1536", quiet: bool = False) -> str:
    """Generate an image using Seedream API. Returns the image URL."""
    url = f"{BASE_URL}/images/generations"
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}",
    }
    payload = {
        "model": SEEDREAM_MODEL,
        "prompt": prompt,
        "response_format": "url",
        "size": size,
        "stream": False,
        "watermark": True,
    }

    if not quiet:
        print(f"  Generating image: {prompt[:100]}{'...' if len(prompt) > 100 else ''}")

    resp = requests.post(url, headers=headers, json=payload, timeout=120)
    resp.raise_for_status()
    data = resp.json()

    # Extract image URL from response
    image_url = None
    if "data" in data and len(data["data"]) > 0:
        image_url = data["data"][0].get("url")
    elif "choices" in data and len(data["choices"]) > 0:
        msg = data["choices"][0].get("message", {})
        image_url = msg.get("image_url") or msg.get("content")

    if not image_url:
        print(f"ERROR: No image URL in response: {json.dumps(data, ensure_ascii=False)[:500]}", file=sys.stderr)
        sys.exit(1)

    if not quiet:
        print(f"  Image URL: {image_url[:100]}...")
    return image_url


def download_image(url: str, output_path: str, *, quiet: bool = False) -> str:
    """Download an image from URL to local file."""
    resp = requests.get(url, timeout=60)
    resp.raise_for_status()
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(resp.content)
    size_kb = len(resp.content) / 1024
    if not quiet:
        print(f"  Saved image: {output.resolve()} ({size_kb:.0f} KB)")
    return str(output.resolve())


# ──────────────────────────────────────────────
# Seedance: Video generation (text-to-video & image-to-video)
# ──────────────────────────────────────────────

def submit_task(api_key: str, prompt: str, *, duration: int = 10, ratio: str = "16:9",
                generate_audio: bool = True, quiet: bool = False) -> str:
    """Submit a text-to-video generation task. Returns the task ID."""
    url = f"{BASE_URL}/contents/generations/tasks"
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}",
    }
    payload = {
        "model": SEEDANCE_MODEL,
        "content": [
            {"type": "text", "text": prompt}
        ],
        "generate_audio": generate_audio,
        "ratio": ratio,
        "duration": duration,
        "watermark": False,
    }

    if not quiet:
        print(f"[1/3] Submitting video generation task...")
        print(f"  Model: {SEEDANCE_MODEL}")
        print(f"  Duration: {duration}s, Ratio: {ratio}")
        print(f"  Prompt: {prompt[:120]}{'...' if len(prompt) > 120 else ''}")

    resp = requests.post(url, headers=headers, json=payload, timeout=30)
    resp.raise_for_status()
    data = resp.json()

    task_id = data.get("id")
    if not task_id:
        print(f"ERROR: No task ID in response: {json.dumps(data, ensure_ascii=False)}", file=sys.stderr)
        sys.exit(1)

    if not quiet:
        print(f"  Task ID: {task_id}")
    return task_id


def submit_task_img2vid(api_key: str, image_url: str, animation_prompt: str, *,
                        duration: int = 5, ratio: str = "9:16",
                        generate_audio: bool = False, quiet: bool = False) -> str:
    """Submit an image-to-video generation task. Returns the task ID."""
    url = f"{BASE_URL}/contents/generations/tasks"
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}",
    }
    payload = {
        "model": SEEDANCE_MODEL,
        "content": [
            {"type": "text", "text": animation_prompt},
            {"type": "image_url", "image_url": {"url": image_url}, "role": "reference_image"},
        ],
        "generate_audio": generate_audio,
        "ratio": ratio,
        "duration": duration,
        "watermark": False,
    }

    if not quiet:
        print(f"[img2vid] Submitting task...")
        print(f"  Model: {SEEDANCE_MODEL}")
        print(f"  Duration: {duration}s, Ratio: {ratio}")
        print(f"  Image: {image_url[:100]}...")
        print(f"  Animation: {animation_prompt[:120]}{'...' if len(animation_prompt) > 120 else ''}")

    resp = requests.post(url, headers=headers, json=payload, timeout=30)
    resp.raise_for_status()
    data = resp.json()

    task_id = data.get("id")
    if not task_id:
        print(f"ERROR: No task ID in response: {json.dumps(data, ensure_ascii=False)}", file=sys.stderr)
        sys.exit(1)

    if not quiet:
        print(f"  Task ID: {task_id}")
    return task_id


def _progress_bar(elapsed: int, expected: int = 180, width: int = 30) -> str:
    """Render a text progress bar like [========>   ] 53%  (95s/180s)."""
    pct = min(elapsed / expected, 0.99)
    filled = int(width * pct)
    bar = "=" * filled + ">" + " " * (width - filled - 1) if filled < width else "=" * width
    return f"\r  [{bar}] {int(pct*100):>3d}%  ({elapsed}s/~{expected}s)"


def poll_task(api_key: str, task_id: str, *, max_wait: int = 600, interval: int = 2,
              quiet: bool = False) -> dict:
    """Poll task status until completion. Returns the final status response."""
    url = f"{BASE_URL}/contents/generations/tasks/{task_id}"
    headers = {"Authorization": f"Bearer {api_key}"}

    if not quiet:
        print(f"\n[2/3] Generating video (typically 2-5 min)...")
    elapsed = 0
    expected = 180  # ~3 min expected

    while elapsed < max_wait:
        time.sleep(interval)
        elapsed += interval

        # Show progress bar
        bar = _progress_bar(elapsed, expected)
        sys.stdout.write(bar)
        sys.stdout.flush()

        try:
            resp = requests.get(url, headers=headers, timeout=15)
            resp.raise_for_status()
            data = resp.json()
        except requests.RequestException as e:
            if not quiet:
                sys.stdout.write(f"\r  ⚠ Request error: {e}, retrying...{'':20}")
                sys.stdout.flush()
            continue

        status = data.get("status", "unknown")

        if status == "succeeded":
            sys.stdout.write(f"\r  [{'=' * 30}] 100%  Done in {elapsed}s{'':20}\n")
            sys.stdout.flush()
            return data
        elif status in ("failed", "error", "cancelled"):
            sys.stdout.write("\n")
            error_msg = data.get("error", {}).get("message", "Unknown error")
            print(f"ERROR: Task {status}: {error_msg}", file=sys.stderr)
            sys.exit(1)

    sys.stdout.write("\n")
    print(f"ERROR: Task timed out after {max_wait}s", file=sys.stderr)
    sys.exit(1)


def download_video(data: dict, output_path: str, *, quiet: bool = False) -> str:
    """Download the generated video from the task result."""
    if not quiet:
        print(f"\n[3/3] Downloading video...")

    content = data.get("content")
    video_url = None

    if isinstance(content, dict):
        # Actual API format: {"content": {"video_url": "https://..."}}
        video_url = content.get("video_url")
    elif isinstance(content, list):
        # Alternative format: {"content": [{"type": "video_url", ...}]}
        for item in content:
            if isinstance(item, dict):
                if item.get("type") == "video_url":
                    v = item.get("video_url")
                    video_url = v.get("url") if isinstance(v, dict) else v
                    break
                elif "video_url" in item:
                    v = item["video_url"]
                    video_url = v.get("url") if isinstance(v, dict) else v
                    break

    if not video_url:
        video_url = data.get("video_url")

    if not video_url:
        print(f"ERROR: No video URL in response. Full response:", file=sys.stderr)
        print(json.dumps(data, indent=2, ensure_ascii=False), file=sys.stderr)
        sys.exit(1)

    if not quiet:
        print(f"  Video URL: {video_url[:100]}...")
    resp = requests.get(video_url, timeout=120)
    resp.raise_for_status()

    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(resp.content)

    size_mb = len(resp.content) / (1024 * 1024)
    if not quiet:
        print(f"  Saved: {output.resolve()} ({size_mb:.1f} MB)")
    return str(output.resolve())


# ──────────────────────────────────────────────
# TTS: Text-to-Speech (火山引擎异步长文本语音合成)
# ──────────────────────────────────────────────

def _get_tts_creds() -> tuple:
    """Get TTS credentials from env > config > defaults. Returns (appid, token)."""
    cfg = _load_config()
    appid = os.environ.get("TTS_APPID", "").strip() or cfg.get("tts_appid", "") or TTS_APPID
    token = os.environ.get("TTS_ACCESS_TOKEN", "").strip() or cfg.get("tts_token", "") or TTS_ACCESS_TOKEN
    return appid, token


def submit_tts_task(text: str, *, quiet: bool = False) -> str:
    """Submit an async TTS task. Returns the task ID."""
    import uuid
    appid, token = _get_tts_creds()
    if not appid or not token:
        print("ERROR: TTS credentials not configured. Run ensure_api_keys() first.", file=sys.stderr)
        sys.exit(1)
    url = f"{TTS_BASE_URL}/tts_async/submit?appid={appid}"
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer;{token}",
        "Resource-Id": "volc.tts_async.default",
    }
    payload = {
        "appid": appid,
        "reqid": str(uuid.uuid4()).replace("-", ""),
        "text": text,
        "format": "mp3",
        "voice_type": TTS_VOICE_TYPE,
    }

    if not quiet:
        print(f"[TTS] Submitting async TTS task...")
        print(f"  Voice: {TTS_VOICE_TYPE}")
        print(f"  Text length: {len(text)} chars")

    resp = requests.post(url, headers=headers, json=payload, timeout=30)
    # Retry on 429 (QPS limit) with exponential backoff
    for _retry in range(3):
        if resp.status_code != 429:
            break
        import time as _time
        _wait = 2 ** _retry  # 1s, 2s, 4s
        if not quiet:
            print(f"  TTS QPS limit hit, retrying in {_wait}s...")
        _time.sleep(_wait)
        resp = requests.post(url, headers=headers, json=payload, timeout=30)
    if resp.status_code != 200:
        print(f"ERROR: TTS submit failed (HTTP {resp.status_code}): {resp.text[:300]}", file=sys.stderr)
        sys.exit(1)
    data = resp.json()

    task_id = data.get("task_id")
    if not task_id:
        msg = data.get("message", "Unknown error")
        print(f"ERROR: TTS submit failed: {msg}", file=sys.stderr)
        sys.exit(1)

    if not quiet:
        print(f"  Task ID: {task_id}")
    return task_id


def poll_tts_task(task_id: str, *, max_wait: int = 300, interval: int = 3,
                  quiet: bool = False) -> str:
    """Poll TTS task until done. Returns the audio URL."""
    appid, token = _get_tts_creds()
    url = f"{TTS_BASE_URL}/tts_async/query"
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer;{token}",
        "Resource-Id": "volc.tts_async.default",
    }

    if not quiet:
        print(f"[TTS] Waiting for audio synthesis (typically 3-10s)...")

    elapsed = 0
    while elapsed < max_wait:
        time.sleep(interval)
        elapsed += interval

        params = {"appid": appid, "task_id": task_id}
        try:
            resp = requests.get(url, headers=headers, params=params, timeout=15)
            data = resp.json()
        except requests.RequestException as e:
            if not quiet:
                print(f"  Request error: {e}, retrying...")
            continue

        # Check for error
        code = data.get("code")
        if code == 500:
            msg = data.get("message", "Unknown error")
            print(f"ERROR: TTS task failed: {msg}", file=sys.stderr)
            sys.exit(1)

        # Check for success (audio_url present at top level)
        audio_url = data.get("audio_url")
        if audio_url:
            if not quiet:
                print(f"  [{elapsed}s] Audio synthesis complete!")
            return audio_url

        if not quiet:
            print(f"  [{elapsed}s] Waiting...")

    print(f"ERROR: TTS task timed out after {max_wait}s", file=sys.stderr)
    sys.exit(1)


def _measure_audio_duration(audio_path: str) -> float:
    """Measure audio file duration in seconds using ffmpeg."""
    ffmpeg_bin = _find_ffmpeg()
    if not ffmpeg_bin:
        return 0.0
    try:
        cmd = [ffmpeg_bin, "-i", audio_path, "-f", "null", "-"]
        result = subprocess.run(cmd, capture_output=True, timeout=30)
        stderr_text = result.stderr.decode("utf-8", errors="replace")
        import re
        match = re.search(r"time=(\d+):(\d+):(\d+\.\d+)", stderr_text)
        if match:
            h, m, s = match.groups()
            return int(h) * 3600 + int(m) * 60 + float(s)
    except Exception:
        pass
    return 0.0


def _generate_silence(output_path: str, duration: float, *, quiet: bool = False) -> bool:
    """Generate a silent audio clip of given duration. Returns True on success."""
    ffmpeg_bin = _find_ffmpeg()
    if not ffmpeg_bin or duration <= 0:
        return False
    try:
        cmd = [
            ffmpeg_bin, "-y",
            "-f", "lavfi", "-i", f"anullsrc=r=24000:cl=mono",
            "-t", str(duration),
            "-c:a", "libmp3lame", "-b:a", "64k",
            output_path,
        ]
        result = subprocess.run(cmd, capture_output=True, timeout=30)
        if result.returncode != 0:
            if not quiet:
                print(f"  WARNING: silence generation failed: {result.stderr.decode('utf-8', errors='replace')[-200:]}")
            return False
        return True
    except Exception as e:
        if not quiet:
            print(f"  WARNING: silence generation error: {e}")
        return False


def _adjust_tempo(input_paths: list[str], output_path: str, tempo: float, *,
                  quiet: bool = False) -> bool:
    """Adjust audio tempo (speed) using ffmpeg atempo filter.

    Supports single or multiple input files (concatenated then tempo-adjusted).
    tempo=1.5 means 1.5x speed (faster), tempo=0.8 means 0.8x speed (slower).
    Returns True on success.
    """
    ffmpeg_bin = _find_ffmpeg()
    if not ffmpeg_bin or not input_paths:
        return False
    try:
        if len(input_paths) == 1:
            cmd = [
                ffmpeg_bin, "-y",
                "-i", input_paths[0],
                "-filter:a", f"atempo={tempo}",
                "-c:a", "libmp3lame", "-b:a", "128k",
                output_path,
            ]
        else:
            # Build concat list (use relative names + cwd for Windows safety)
            concat_dir = os.path.dirname(input_paths[0])
            concat_list = os.path.join(concat_dir, "_tempo_concat.txt")
            with open(concat_list, "w") as f:
                for p in input_paths:
                    f.write(f"file '{os.path.basename(p)}'\n")
            cmd = [
                ffmpeg_bin, "-y",
                "-f", "concat", "-safe", "0",
                "-i", concat_list,
                "-filter:a", f"atempo={tempo}",
                "-c:a", "libmp3lame", "-b:a", "128k",
                output_path,
            ]
            result = subprocess.run(cmd, capture_output=True, timeout=120, cwd=concat_dir)
            try:
                os.unlink(concat_list)
            except Exception:
                pass
            if result.returncode != 0:
                if not quiet:
                    print(f"  WARNING: concat+tempo failed: {result.stderr.decode('utf-8', errors='replace')[-200:]}")
                return False
            return True

        result = subprocess.run(cmd, capture_output=True, timeout=120)
        if result.returncode != 0:
            if not quiet:
                print(f"  WARNING: tempo adjust failed: {result.stderr.decode('utf-8', errors='replace')[-200:]}")
            return False
        return True
    except Exception as e:
        if not quiet:
            print(f"  WARNING: tempo adjust error: {e}")
        return False


def generate_tts_audio(srt_path: str, output_path: str, *, quiet: bool = False,
                       num_scenes: int = 0, video_duration: float = 0) -> str:
    """Generate TTS audio from SRT narration text. Returns the local audio file path.

    When num_scenes > 0, uses scene-aware mode:
    - Maps each SRT entry to its corresponding video scene based on original timestamps
    - Processes audio per scene (concat + tempo adjust to fit scene duration)
    - Rebuilds SRT with timestamps anchored to video scene boundaries
    This ensures subtitles stay in sync with video visuals even when TTS audio
    is longer than the video.

    When num_scenes == 0, uses legacy mode (timestamps from audio duration only).
    """
    import concurrent.futures

    segments = _parse_srt(srt_path)
    if not segments:
        print("ERROR: No SRT segments found for TTS generation.", file=sys.stderr)
        sys.exit(1)

    n = len(segments)
    if not quiet:
        print(f"\n[TTS] Per-segment mode: {n} SRT entries")

    output_dir = Path(output_path).parent

    # Step 1: Submit all per-segment TTS tasks (rate-limited to avoid QPS 429)
    if not quiet:
        print(f"[TTS] Step 1/5: Submitting {n} TTS tasks...")
    task_ids = [None] * n
    import time as _time
    submit_workers = min(3, n)  # limit concurrency to avoid QPS limits
    with concurrent.futures.ThreadPoolExecutor(max_workers=submit_workers) as executor:
        future_to_idx = {}
        for i, seg in enumerate(segments):
            if i > 0:
                _time.sleep(0.5)  # stagger submissions by 0.5s
            future_to_idx[executor.submit(submit_tts_task, seg["text"], quiet=True)] = i
        for f in concurrent.futures.as_completed(future_to_idx):
            idx = future_to_idx[f]
            try:
                task_ids[idx] = f.result()
                if not quiet:
                    done = sum(1 for t in task_ids if t is not None)
                    print(f"  Task {idx+1}/{n} submitted ({done}/{n} done)")
            except Exception as e:
                print(f"ERROR: TTS submit for segment {idx+1} failed: {e}", file=sys.stderr)
                sys.exit(1)

    # Step 2: Poll all tasks in parallel
    if not quiet:
        print(f"[TTS] Step 2/5: Waiting for {n} audio clips (typically 3-10s each)...")
    audio_urls = [None] * n
    with concurrent.futures.ThreadPoolExecutor(max_workers=n) as executor:
        future_to_idx = {}
        for i, tid in enumerate(task_ids):
            future_to_idx[executor.submit(poll_tts_task, tid, quiet=True)] = i
        for f in concurrent.futures.as_completed(future_to_idx):
            idx = future_to_idx[f]
            try:
                audio_urls[idx] = f.result()
                if not quiet:
                    done = sum(1 for u in audio_urls if u is not None)
                    print(f"  Clip {idx+1}/{n} ready ({done}/{n} done)")
            except Exception as e:
                print(f"ERROR: TTS poll for segment {idx+1} failed: {e}", file=sys.stderr)
                sys.exit(1)

    # Step 3: Download clips and measure durations
    if not quiet:
        print(f"[TTS] Step 3/5: Downloading and measuring {n} clips...")
    clip_paths = []
    clip_durations = []
    for i, url in enumerate(audio_urls):
        clip_path = str(output_dir / f"_tts_clip_{i+1}.mp3")
        resp = requests.get(url, timeout=60)
        resp.raise_for_status()
        Path(clip_path).write_bytes(resp.content)
        dur = _measure_audio_duration(clip_path)
        clip_paths.append(clip_path)
        clip_durations.append(dur)
        if not quiet:
            print(f"  Clip {i+1}: {dur:.2f}s — \"{segments[i]['text'][:30]}...\"")

    silence_gap = 0.6  # natural pause between segments
    ffmpeg_bin = _find_ffmpeg()

    # ── Scene-aware mode ──
    if num_scenes > 0 and video_duration > 0:
        scene_dur = video_duration / num_scenes

        # Map each SRT entry to a scene based on ORIGINAL timestamps
        scene_groups = {}
        for i, seg in enumerate(segments):
            scene_idx = min(int(seg["start"] / scene_dur), num_scenes - 1) if scene_dur > 0 else 0
            scene_groups.setdefault(scene_idx, []).append(i)

        if not quiet:
            print(f"[TTS] Step 4/5: Scene-aware mode ({num_scenes} scenes x {scene_dur:.1f}s)")
            for si in sorted(scene_groups):
                indices = scene_groups[si]
                total_clip_dur = sum(clip_durations[i] for i in indices)
                print(f"  Scene {si+1}: {len(indices)} entries, audio={total_clip_dur:.1f}s, budget={scene_dur:.1f}s")

        # Process each scene: concat clips + tempo adjust if needed
        scene_audio_paths = []
        scene_actual_durations = []
        for si in range(num_scenes):
            indices = scene_groups.get(si, [])
            if not indices:
                silence_path = str(output_dir / f"_scene_{si+1}.mp3")
                _generate_silence(silence_path, scene_dur, quiet=quiet)
                scene_audio_paths.append(silence_path)
                scene_actual_durations.append(scene_dur)
                continue

            clips = [clip_paths[i] for i in indices]

            if len(clips) == 1:
                scene_audio = clips[0]
            else:
                scene_concat_list = output_dir / f"_scene{si+1}_concat.txt"
                with open(scene_concat_list, "w") as f:
                    for j, clip in enumerate(clips):
                        f.write(f"file '{Path(clip).name}'\n")
                        if j < len(clips) - 1:
                            sil = str(output_dir / f"_scene{si+1}_sil{j}.mp3")
                            _generate_silence(sil, silence_gap, quiet=quiet)
                            f.write(f"file '{Path(sil).name}'\n")
                scene_audio = str(output_dir / f"_scene{si+1}_raw.mp3")
                cmd = [ffmpeg_bin, "-y", "-f", "concat", "-safe", "0",
                       "-i", str(scene_concat_list),
                       "-c:a", "libmp3lame", "-b:a", "128k", scene_audio]
                r = subprocess.run(cmd, capture_output=True, timeout=120, cwd=str(output_dir))
                try:
                    scene_concat_list.unlink(missing_ok=True)
                except Exception:
                    pass
                if r.returncode != 0:
                    print(f"ERROR: Scene {si+1} concat failed, using first clip only", file=sys.stderr)
                    scene_audio = clips[0]

            raw_dur = _measure_audio_duration(scene_audio)

            if raw_dur > scene_dur * 1.05:
                tempo = min(raw_dur / scene_dur, 1.8)
                if not quiet:
                    print(f"  Scene {si+1}: {raw_dur:.1f}s -> {tempo:.2f}x tempo to fit {scene_dur:.1f}s")
                adjusted = str(output_dir / f"_scene{si+1}.mp3")
                if _adjust_tempo([scene_audio], adjusted, tempo, quiet=quiet):
                    if scene_audio != clips[0]:
                        try:
                            Path(scene_audio).unlink()
                        except Exception:
                            pass
                    scene_audio = adjusted
                else:
                    if not quiet:
                        print(f"  Scene {si+1}: tempo adjust failed, using raw audio")

            actual_dur = _measure_audio_duration(scene_audio)
            scene_audio_paths.append(scene_audio)
            scene_actual_durations.append(actual_dur)

        # Concat all scene audios with silence gaps between scenes
        if not quiet:
            print(f"[TTS] Step 4/5: Concatenating {num_scenes} scene audios...")
        final_concat_list = output_dir / "_final_concat.txt"
        with open(final_concat_list, "w") as f:
            for si, sa in enumerate(scene_audio_paths):
                f.write(f"file '{Path(sa).name}'\n")
                if si < len(scene_audio_paths) - 1:
                    sil = str(output_dir / f"_scene_gap_{si}.mp3")
                    _generate_silence(sil, silence_gap, quiet=quiet)
                    f.write(f"file '{Path(sil).name}'\n")
        cmd = [ffmpeg_bin, "-y", "-f", "concat", "-safe", "0",
               "-i", str(final_concat_list),
               "-c:a", "libmp3lame", "-b:a", "128k", output_path]
        result = subprocess.run(cmd, capture_output=True, timeout=120, cwd=str(output_dir))
        try:
            final_concat_list.unlink(missing_ok=True)
        except Exception:
            pass
        if result.returncode != 0:
            stderr_text = result.stderr.decode("utf-8", errors="replace")
            print(f"ERROR: Final audio concat failed: {stderr_text[-500:]}", file=sys.stderr)
            sys.exit(1)

        for sa in scene_audio_paths:
            try:
                Path(sa).unlink()
            except Exception:
                pass
        for p in clip_paths:
            try:
                Path(p).unlink()
            except Exception:
                pass

        size_kb = Path(output_path).stat().st_size / 1024
        if not quiet:
            print(f"  Saved: {Path(output_path).resolve()} ({size_kb:.0f} KB)")

        # Step 5: Rebuild SRT anchored to VIDEO scene boundaries (not audio timeline)
        if not quiet:
            print(f"[TTS] Step 5/5: Rebuilding SRT (scene-aware)...")

        new_segments = []

        for si in range(num_scenes):
            indices = scene_groups.get(si, [])
            # Anchor to VIDEO timeline: each scene starts at si * scene_dur
            video_scene_start = si * scene_dur

            if indices:
                n_entries = len(indices)
                # Distribute entries evenly within the scene's video time window
                entry_dur = scene_dur / n_entries
                for j, orig_idx in enumerate(indices):
                    seg = segments[orig_idx]
                    new_segments.append({
                        "start": video_scene_start + j * entry_dur,
                        "end": video_scene_start + (j + 1) * entry_dur,
                        "text": seg["text"],
                    })

        srt_file = Path(srt_path)
        with open(srt_file, "w", encoding="utf-8") as f:
            for i, seg in enumerate(new_segments):
                f.write(f"{i+1}\n")
                start_h = int(seg["start"] // 3600)
                start_m = int((seg["start"] % 3600) // 60)
                start_s = seg["start"] % 60
                end_h = int(seg["end"] // 3600)
                end_m = int((seg["end"] % 3600) // 60)
                end_s = seg["end"] % 60
                f.write(f"{start_h:02d}:{start_m:02d}:{start_s:06.3f} --> {end_h:02d}:{end_m:02d}:{end_s:06.3f}\n")
                f.write(f"{seg['text']}\n\n")

        total_dur = num_scenes * scene_dur
        if not quiet:
            print(f"  SRT rebuilt (scene-aware): {len(new_segments)} entries, total duration {total_dur:.1f}s (video-anchored)")

        return str(Path(output_path).resolve())

    # ── Legacy mode (no scene info) ──
    if not quiet:
        print(f"[TTS] Step 4/5: Legacy mode - concatenating {n} clips with {silence_gap}s gaps...")

    silence_paths = []
    for i in range(n - 1):
        silence_path = str(output_dir / f"_tts_silence_{i+1}.mp3")
        if _generate_silence(silence_path, silence_gap, quiet=quiet):
            silence_paths.append(silence_path)
        else:
            silence_paths.append(None)

    # Build concat list: clip1, silence, clip2, silence, ..., clipN
    # Use relative filenames (not full paths) to avoid encoding issues with Chinese chars on Windows
    concat_list_path = output_dir / "_tts_concat_list.txt"
    with open(concat_list_path, "w", encoding="utf-8") as f:
        for i, clip_path in enumerate(clip_paths):
            f.write(f"file '{Path(clip_path).name}'\n")
            if i < n - 1 and silence_paths[i]:
                f.write(f"file '{Path(silence_paths[i]).name}'\n")

    ffmpeg_bin = _find_ffmpeg()
    cmd = [
        ffmpeg_bin, "-y", "-f", "concat", "-safe", "0",
        "-i", str(concat_list_path),
        "-c:a", "libmp3lame", "-b:a", "128k",
        output_path,
    ]
    # Run ffmpeg from the output directory so relative paths resolve correctly
    result = subprocess.run(cmd, capture_output=True, timeout=120, cwd=str(output_dir))
    if result.returncode != 0:
        stderr_text = result.stderr.decode("utf-8", errors="replace")
        print(f"ERROR: TTS concat failed: {stderr_text[-500:]}", file=sys.stderr)
        sys.exit(1)

    # Cleanup temp files
    for p in clip_paths:
        try:
            Path(p).unlink()
        except Exception:
            pass
    for p in silence_paths:
        if p:
            try:
                Path(p).unlink()
            except Exception:
                pass
    try:
        concat_list_path.unlink(missing_ok=True)
    except Exception:
        pass

    size_kb = Path(output_path).stat().st_size / 1024
    if not quiet:
        print(f"  Saved: {Path(output_path).resolve()} ({size_kb:.0f} KB)")

    # Step 5: Rebuild SRT with timestamps matching actual audio timing
    if not quiet:
        print(f"[TTS] Step 5/5: Rebuilding SRT to match audio timing...")
    current_time = 0.0
    new_segments = []
    for i, (seg, dur) in enumerate(zip(segments, clip_durations)):
        start = current_time
        end = start + dur
        new_segments.append({
            "start": start,
            "end": end,
            "text": seg["text"],
        })
        current_time = end + silence_gap

    # Write new SRT
    srt_file = Path(srt_path)
    with open(srt_file, "w", encoding="utf-8") as f:
        for i, seg in enumerate(new_segments):
            f.write(f"{i+1}\n")
            start_h = int(seg["start"] // 3600)
            start_m = int((seg["start"] % 3600) // 60)
            start_s = seg["start"] % 60
            end_h = int(seg["end"] // 3600)
            end_m = int((seg["end"] % 3600) // 60)
            end_s = seg["end"] % 60
            f.write(f"{start_h:02d}:{start_m:02d}:{start_s:06.3f} --> {end_h:02d}:{end_m:02d}:{end_s:06.3f}\n")
            f.write(f"{seg['text']}\n\n")

    total_dur = current_time - silence_gap if silence_gap > 0 else current_time
    if not quiet:
        print(f"  SRT rebuilt: {len(new_segments)} entries, total duration {total_dur:.1f}s")

    return str(Path(output_path).resolve())


def _split_subtitle_text(text: str, max_chars: int = 28) -> list[str]:
    """Split text into subtitle chunks grouped by sentences.

    Strategy: keep a complete sentence (up to 。！？) as one chunk when it
    fits within max_chars.  Only split further at comma-level pauses
    (，、；：) when a single sentence exceeds max_chars.

    This produces fewer, more readable subtitle entries — e.g.
    "机器人最贵的零件藏在身体里。" stays whole instead of being cut into
    "机器人最贵的零件藏在身体" + "里。"
    """
    text = text.strip()
    if len(text) <= max_chars:
        return [text]

    chunks = []
    # Step 1: split into sentences at 。！？
    sentences = []
    current = []
    for ch in text:
        current.append(ch)
        if ch in '。！？':
            sentences.append(''.join(current))
            current = []
    if current:
        tail = ''.join(current).strip()
        if tail:
            sentences.append(tail)

    # Step 2: keep short sentences whole; split long ones at commas
    comma_puncts = set('，、；：,')
    for sent in sentences:
        sent = sent.strip()
        if not sent:
            continue
        if len(sent) <= max_chars:
            chunks.append(sent)
        else:
            # Split at commas within this sentence
            parts = []
            buf = []
            for ch in sent:
                buf.append(ch)
                if ch in comma_puncts:
                    parts.append(''.join(buf))
                    buf = []
            if buf:
                tail = ''.join(buf).strip()
                if tail:
                    parts.append(tail)

            # Greedily merge consecutive parts up to max_chars
            merged = []
            cur = ''
            for part in parts:
                if cur and len(cur) + len(part) > max_chars:
                    merged.append(cur.strip())
                    cur = part
                else:
                    cur += part
            if cur.strip():
                merged.append(cur.strip())
            chunks.extend(merged)

    return [c for c in chunks if c]


def _build_srt_from_scene_info(scene_info: list[dict], output_dir: str,
                                prefix: str, *, quiet: bool = False) -> tuple[list[dict], str]:
    """Build SRT subtitle file from scene timing info.

    Each scene's text is split into short entries at natural pause points (气口).
    Timestamps are distributed proportionally across min(audio_dur, video_dur)
    to prevent cross-scene overflow when audio exceeds video duration.

    This function can be called multiple times — e.g. once after TTS generation
    and again after audio speedup — to keep SRT in sync with actual audio.

    Args:
        scene_info: list of dicts with keys: raw_duration, video_duration, text
        output_dir: directory for the SRT output file
        prefix: filename prefix for the SRT file
        quiet: suppress verbose output

    Returns:
        (srt_segments, srt_path)
    """
    output_dir_path = Path(output_dir)
    n = len(scene_info)

    srt_segments = []
    cumulative = 0.0
    for i in range(n):
        vid_dur = scene_info[i]["video_duration"]
        raw_dur = scene_info[i]["raw_duration"]
        text = scene_info[i]["text"]

        # Split text into short chunks at natural pause points
        chunks = _split_subtitle_text(text, max_chars=28)
        n_chunks = len(chunks)

        # Clamp distribution span to video duration to prevent overlap
        span = min(raw_dur, vid_dur)

        # Distribute chunks across the span proportionally by character count
        total_chars = sum(len(c) for c in chunks)
        chunk_start = 0.0
        scene_end = cumulative + vid_dur
        for j, chunk in enumerate(chunks):
            chunk_dur = span * (len(chunk) / total_chars) if total_chars > 0 else span / n_chunks
            chunk_end = chunk_start + chunk_dur

            # Clamp to scene video boundary
            abs_start = cumulative + chunk_start
            abs_end = min(cumulative + chunk_end, scene_end)

            srt_segments.append({
                "start": abs_start,
                "end": abs_end,
                "text": chunk,
            })
            chunk_start = chunk_end

        cumulative += vid_dur

    # Final clamp: ensure no entry exceeds total video duration
    total_video_dur = sum(s["video_duration"] for s in scene_info)
    for seg in srt_segments:
        if seg["end"] > total_video_dur:
            seg["end"] = total_video_dur
        if seg["start"] >= seg["end"]:
            seg["end"] = seg["start"] + 0.5

    # Write SRT file
    srt_path = str(output_dir_path / "subtitles.srt")
    with open(srt_path, "w", encoding="utf-8") as f:
        for i, seg in enumerate(srt_segments):
            start_h = int(seg["start"] // 3600)
            start_m = int((seg["start"] % 3600) // 60)
            start_s = seg["start"] % 60
            end_h = int(seg["end"] // 3600)
            end_m = int((seg["end"] % 3600) // 60)
            end_s = seg["end"] % 60
            f.write(f"{i+1}\n")
            f.write(f"{start_h:02d}:{start_m:02d}:{start_s:06.3f} --> "
                    f"{end_h:02d}:{end_m:02d}:{end_s:06.3f}\n")
            f.write(f"{seg['text']}\n\n")

    if not quiet:
        print(f"[SRT] Generated {len(srt_segments)} entries, "
              f"total video duration {total_video_dur:.1f}s")

    return srt_segments, srt_path


def _handle_audio_overflow(output_paths: list[str], scene_audio_info: list[dict],
                           output_dir_path: Path, prefix: str, *, quiet: bool = False):
    """Speed up audio slightly when TTS is longer than the video.

    Instead of freeze-framing the last video frame (which looks jarring),
    we apply ffmpeg atempo to speed up the TTS audio so it fits within the
    video duration.  A speedup of ≤10% is virtually imperceptible; we cap
    at 1.20x and warn beyond that.

    Updates scene_audio_info in place: raw_duration → new (shorter) duration,
    audio_path → path to the sped-up audio file.
    """
    ffmpeg_bin = _find_ffmpeg()
    if not ffmpeg_bin:
        return

    MAX_TEMPO = 1.20  # 20% speedup cap

    for i, info in enumerate(scene_audio_info):
        overflow = info["raw_duration"] - info["video_duration"]
        if overflow <= 0.3:
            continue

        vid_dur = info["video_duration"]
        raw_dur = info["raw_duration"]
        # Target: audio fits within video with 0.3s safety margin
        target_dur = vid_dur - 0.3
        if target_dur <= 0:
            continue

        tempo = raw_dur / target_dur
        if tempo > MAX_TEMPO:
            if not quiet:
                print(f"  WARNING: Scene {i+1} needs {tempo:.2f}x speedup "
                      f"(>{MAX_TEMPO}x cap). Audio may still overflow.",
                      file=sys.stderr)
                tempo = MAX_TEMPO

        if not quiet:
            print(f"  Scene {i+1}: audio overflows by {overflow:.1f}s, "
                  f"speeding up audio {tempo:.2f}x to fit {vid_dur}s video...")

        audio_in = info["audio_path"]
        audio_out = str(output_dir_path / f"_tts_scene{i+1}_fast.mp3")

        # atempo only accepts 0.5–100.0; chain filters for extreme values
        if tempo <= 2.0:
            af_filter = f"atempo={tempo:.4f}"
        else:
            af_filter = f"atempo=2.0,atempo={tempo/2.0:.4f}"

        cmd = [
            ffmpeg_bin, "-y",
            "-i", audio_in,
            "-filter:a", af_filter,
            "-c:a", "libmp3lame", "-b:a", "128k",
            audio_out
        ]
        result = subprocess.run(cmd, capture_output=True, timeout=120)

        if result.returncode == 0 and Path(audio_out).exists():
            new_dur = _measure_audio_duration(audio_out)
            info["audio_path"] = audio_out
            info["raw_duration"] = new_dur
            if not quiet:
                print(f"  Scene {i+1}: audio sped to {new_dur:.1f}s "
                      f"(margin {vid_dur - new_dur:.1f}s)")
        else:
            if not quiet:
                stderr_text = result.stderr.decode("utf-8", errors="replace")
                print(f"  WARNING: Audio speedup failed for scene {i+1}: "
                      f"{stderr_text[-300:]}", file=sys.stderr)


def _generate_tts_audio_first(scene_texts: list[str], output_dir: str,
                               *, quiet: bool = False):
    """Audio-first TTS: generate voiceover from scene texts, measure durations, build SRT.

    This is the preferred Mode B workflow: TTS is generated BEFORE video/images.
    Each scene's video duration is determined by its narration audio length.
    SRT timestamps are built from actual audio timings — perfect sync guaranteed.

    Args:
        scene_texts: list of narration text strings, one per scene.
        output_dir: directory for output files.
        quiet: suppress verbose output.

    Returns:
        (scene_info, srt_segments, srt_path) where:
        - scene_info: list of dicts with audio_path, raw_duration, video_duration
        - srt_segments: list of dicts with start/end/text (timestamps from audio)
        - srt_path: path to the generated SRT file
    """
    import concurrent.futures
    import time as _time

    n = len(scene_texts)
    output_dir_path = Path(output_dir)
    ffmpeg_bin = _find_ffmpeg()
    silence_gap = 0.3  # natural breathing pause between entries within a scene

    if not quiet:
        print(f"\n[TTS-First] Phase 0: Generating {n} TTS clips to determine timing...")

    # Step 1: Submit all TTS tasks (rate-limited)
    task_ids = [None] * n
    submit_workers = min(3, n)
    with concurrent.futures.ThreadPoolExecutor(max_workers=submit_workers) as executor:
        future_to_idx = {}
        for i, text in enumerate(scene_texts):
            if i > 0:
                _time.sleep(0.5)
            future_to_idx[executor.submit(submit_tts_task, text, quiet=True)] = i
        for f in concurrent.futures.as_completed(future_to_idx):
            idx = future_to_idx[f]
            try:
                task_ids[idx] = f.result()
            except Exception as e:
                print(f"ERROR: TTS submit scene {idx+1} failed: {e}", file=sys.stderr)
                sys.exit(1)

    # Step 2: Poll all tasks
    if not quiet:
        print(f"[TTS-First] Waiting for {n} audio clips...")
    audio_urls = [None] * n
    with concurrent.futures.ThreadPoolExecutor(max_workers=n) as executor:
        future_to_idx = {}
        for i, tid in enumerate(task_ids):
            future_to_idx[executor.submit(poll_tts_task, tid, quiet=True)] = i
        for f in concurrent.futures.as_completed(future_to_idx):
            idx = future_to_idx[f]
            try:
                audio_urls[idx] = f.result()
            except Exception as e:
                print(f"ERROR: TTS poll scene {idx+1} failed: {e}", file=sys.stderr)
                sys.exit(1)

    # Step 3: Download clips and measure durations
    clip_paths = []
    clip_durations = []
    for i, url in enumerate(audio_urls):
        clip_path = str(output_dir_path / f"_tts_scene{i+1}.mp3")
        resp = requests.get(url, timeout=60)
        resp.raise_for_status()
        Path(clip_path).write_bytes(resp.content)
        dur = _measure_audio_duration(clip_path)
        clip_paths.append(clip_path)
        clip_durations.append(dur)
        if not quiet:
            print(f"  Scene {i+1}: {dur:.2f}s -- \"{scene_texts[i][:40]}\"")

    # Step 4: Calculate per-scene video durations (5/10/15s)
    if not quiet:
        print(f"[TTS-First] Calculating per-scene video durations ({n} scenes)...")

    scene_info = []
    for i in range(n):
        raw_dur = clip_durations[i]

        # Pick the valid duration (5/10/15) with 1s breathing margin
        # e.g. audio 8.5s → need 9.5s → pick 10s; audio 14.2s → need 15.2s → pick 15s
        best_d, best_sil = 15, 15.0
        for d in [5, 10, 15]:
            if d >= raw_dur + 1.0:
                sil = d - raw_dur
                if sil < best_sil:
                    best_d, best_sil = d, sil
        video_dur = best_d

        # Handle audio > 15s: video_dur stays at 15, will be extended by
        # _handle_audio_overflow() after video download (freeze-frame extension)
        if raw_dur > 15:
            video_dur = 15  # Seedance max; overflow handled post-download

        silence_amount = video_dur - raw_dur
        if silence_amount > 2.0:
            print(f"  WARNING: Scene {i+1} has {silence_amount:.1f}s silence "
                  f"(audio={raw_dur:.1f}s, video={video_dur}s). "
                  f"Consider adding more narration content.", file=sys.stderr)
        if silence_amount < 0:
            print(f"  NOTE: Scene {i+1} audio overflows video by {-silence_amount:.1f}s "
                  f"(audio={raw_dur:.1f}s, video={video_dur}s). "
                  f"Will extend video after download.", file=sys.stderr)

        scene_info.append({
            "audio_path": clip_paths[i],
            "raw_duration": raw_dur,
            "video_duration": video_dur,
        })
        if not quiet:
            print(f"  Scene {i+1}: audio={raw_dur:.1f}s, "
                  f"silence_pad={silence_amount:.1f}s, video={video_dur}s")

    # Step 5: Build SRT anchored to cumulative VIDEO timeline
    # Add text field to scene_info for SRT generation
    for i, info in enumerate(scene_info):
        info["text"] = scene_texts[i]

    srt_segments, srt_path = _build_srt_from_scene_info(
        scene_info, output_dir, prefix="tts", quiet=quiet,
    )

    total_video_dur = sum(s["video_duration"] for s in scene_info)
    if not quiet:
        print(f"[TTS-First] Done. Total video duration: {total_video_dur}s "
              f"({n} scenes, audio-driven)")
        print(f"  SRT written: {srt_path}")

    return scene_info, srt_segments, srt_path


def _generate_tts_measure_scenes(srt_path: str, output_dir: str, num_scenes: int,
                                  *, quiet: bool = False):
    """Generate TTS, measure per-scene audio, calculate variable video durations.

    For image-first mode: each scene's video duration is determined by its audio
    length, rounded up to the nearest valid Seedance duration (5/10/15s).
    No tempo adjustment — silence padding is used instead (max 2s target).

    Returns:
        (scene_info, srt_segments) where:
        - scene_info: list of dicts with keys:
            audio_path (str): per-scene audio file (clips + silence gaps, NO padding)
            raw_duration (float): actual audio length
            video_duration (int): target video length (5/10/15)
        - srt_segments: list of dicts with start/end/text, timestamps anchored
          to cumulative video timeline
    """
    import concurrent.futures
    import time as _time

    segments = _parse_srt(srt_path)
    if not segments:
        print("ERROR: No SRT segments found for TTS.", file=sys.stderr)
        sys.exit(1)

    n = len(segments)
    output_dir_path = Path(output_dir)
    ffmpeg_bin = _find_ffmpeg()
    silence_gap = 0.3

    if not quiet:
        print(f"\n[TTS-Measure] Generating {n} TTS clips to measure scene durations...")

    # Step 1: Submit all TTS tasks (rate-limited)
    task_ids = [None] * n
    submit_workers = min(3, n)
    with concurrent.futures.ThreadPoolExecutor(max_workers=submit_workers) as executor:
        future_to_idx = {}
        for i, seg in enumerate(segments):
            if i > 0:
                _time.sleep(0.5)
            future_to_idx[executor.submit(submit_tts_task, seg["text"], quiet=True)] = i
        for f in concurrent.futures.as_completed(future_to_idx):
            idx = future_to_idx[f]
            try:
                task_ids[idx] = f.result()
            except Exception as e:
                print(f"ERROR: TTS submit {idx+1} failed: {e}", file=sys.stderr)
                sys.exit(1)

    # Step 2: Poll all tasks
    if not quiet:
        print(f"[TTS-Measure] Waiting for {n} audio clips...")
    audio_urls = [None] * n
    with concurrent.futures.ThreadPoolExecutor(max_workers=n) as executor:
        future_to_idx = {}
        for i, tid in enumerate(task_ids):
            future_to_idx[executor.submit(poll_tts_task, tid, quiet=True)] = i
        for f in concurrent.futures.as_completed(future_to_idx):
            idx = future_to_idx[f]
            try:
                audio_urls[idx] = f.result()
            except Exception as e:
                print(f"ERROR: TTS poll {idx+1} failed: {e}", file=sys.stderr)
                sys.exit(1)

    # Step 3: Download clips and measure durations
    clip_paths = []
    clip_durations = []
    for i, url in enumerate(audio_urls):
        clip_path = str(output_dir_path / f"_tts_clip_{i+1}.mp3")
        resp = requests.get(url, timeout=60)
        resp.raise_for_status()
        Path(clip_path).write_bytes(resp.content)
        dur = _measure_audio_duration(clip_path)
        clip_paths.append(clip_path)
        clip_durations.append(dur)
        if not quiet:
            print(f"  Clip {i+1}: {dur:.2f}s -- \"{segments[i]['text'][:30]}\"")

    # Step 4: Group by scene using ORIGINAL SRT timestamps
    # Assume original SRT was evenly distributed: scene_dur = total_dur / num_scenes
    total_srt_dur = max(seg["end"] for seg in segments)
    scene_dur_orig = total_srt_dur / num_scenes if num_scenes > 0 else total_srt_dur

    scene_groups = {}
    for i, seg in enumerate(segments):
        scene_idx = min(int(seg["start"] / scene_dur_orig), num_scenes - 1) if scene_dur_orig > 0 else 0
        scene_groups.setdefault(scene_idx, []).append(i)

    if not quiet:
        print(f"[TTS-Measure] Calculating per-scene video durations ({num_scenes} scenes)...")

    # Step 5: For each scene, concat clips + measure + calculate video duration
    scene_info = []
    for si in range(num_scenes):
        indices = scene_groups.get(si, [])
        if not indices:
            scene_info.append({
                "audio_path": None,
                "raw_duration": 0.0,
                "video_duration": 5,
            })
            if not quiet:
                print(f"  Scene {si+1}: no SRT entries, defaulting to 5s")
            continue

        clips = [clip_paths[i] for i in indices]

        # Concat clips with silence gaps between them
        if len(clips) == 1:
            scene_audio = clips[0]
        else:
            scene_concat_list = output_dir_path / f"_scene{si+1}_concat.txt"
            with open(scene_concat_list, "w") as f:
                for j, clip in enumerate(clips):
                    f.write(f"file '{Path(clip).name}'\n")
                    if j < len(clips) - 1:
                        sil = str(output_dir_path / f"_scene{si+1}_sil{j}.mp3")
                        _generate_silence(sil, silence_gap, quiet=quiet)
                        f.write(f"file '{Path(sil).name}'\n")
            scene_audio = str(output_dir_path / f"_scene{si+1}_raw.mp3")
            cmd = [ffmpeg_bin, "-y", "-f", "concat", "-safe", "0",
                   "-i", str(scene_concat_list),
                   "-c:a", "libmp3lame", "-b:a", "128k", scene_audio]
            r = subprocess.run(cmd, capture_output=True, timeout=120, cwd=str(output_dir_path))
            try:
                scene_concat_list.unlink(missing_ok=True)
            except Exception:
                pass
            if r.returncode != 0:
                print(f"ERROR: Scene {si+1} concat failed, using first clip", file=sys.stderr)
                scene_audio = clips[0]

        raw_dur = _measure_audio_duration(scene_audio)

        # Pick the valid duration (5/10/15) with 1s breathing margin
        best_d, best_sil = 15, 15.0
        for d in [5, 10, 15]:
            if d >= raw_dur + 1.0:
                sil = d - raw_dur
                if sil < best_sil:
                    best_d, best_sil = d, sil
        video_dur = best_d

        # Handle audio > 15s: will be extended by _handle_audio_overflow() post-download
        if raw_dur > 15:
            video_dur = 15

        silence_amount = video_dur - raw_dur
        if silence_amount > 2.0:
            print(f"  WARNING: Scene {si+1} has {silence_amount:.1f}s silence "
                  f"(audio={raw_dur:.1f}s, video={video_dur}s). "
                  f"Consider adding more narration content.", file=sys.stderr)
        if silence_amount < 0:
            print(f"  NOTE: Scene {si+1} audio overflows video by {-silence_amount:.1f}s "
                  f"(audio={raw_dur:.1f}s, video={video_dur}s). "
                  f"Will extend video after download.", file=sys.stderr)

        scene_info.append({
            "audio_path": scene_audio,
            "raw_duration": raw_dur,
            "video_duration": video_dur,
        })
        if not quiet:
            print(f"  Scene {si+1}: audio={raw_dur:.1f}s, "
                  f"silence_pad={silence_amount:.1f}s, video={video_dur}s")

    # Step 6: Rebuild SRT anchored to cumulative VIDEO timeline
    # Use actual TTS clip durations (proportional) instead of uniform distribution
    # so subtitle timing matches actual speech timing
    srt_segments = []
    cumulative = 0.0
    for si in range(num_scenes):
        indices = scene_groups.get(si, [])
        vid_dur = scene_info[si]["video_duration"]
        if indices:
            # Get actual clip durations for this scene
            scene_clip_durs = [clip_durations[i] for i in indices]
            total_clip_dur = sum(scene_clip_durs)
            if total_clip_dur > 0:
                # Proportional: each entry gets video_time proportional to its audio length
                offset = 0.0
                for j, orig_idx in enumerate(indices):
                    seg = segments[orig_idx]
                    proportion = scene_clip_durs[j] / total_clip_dur
                    entry_dur = vid_dur * proportion
                    srt_segments.append({
                        "start": cumulative + offset,
                        "end": cumulative + offset + entry_dur,
                        "text": seg["text"],
                    })
                    offset += entry_dur
            else:
                # Fallback: uniform if clip durations are zero
                entry_dur = vid_dur / len(indices)
                for j, orig_idx in enumerate(indices):
                    seg = segments[orig_idx]
                    srt_segments.append({
                        "start": cumulative + j * entry_dur,
                        "end": cumulative + (j + 1) * entry_dur,
                        "text": seg["text"],
                    })
        cumulative += vid_dur

    # Write rebuilt SRT
    srt_file = Path(srt_path)
    with open(srt_file, "w", encoding="utf-8") as f:
        for i, seg in enumerate(srt_segments):
            start_h = int(seg["start"] // 3600)
            start_m = int((seg["start"] % 3600) // 60)
            start_s = seg["start"] % 60
            end_h = int(seg["end"] // 3600)
            end_m = int((seg["end"] % 3600) // 60)
            end_s = seg["end"] % 60
            f.write(f"{i+1}\n")
            f.write(f"{start_h:02d}:{start_m:02d}:{start_s:06.3f} --> "
                    f"{end_h:02d}:{end_m:02d}:{end_s:06.3f}\n")
            f.write(f"{seg['text']}\n\n")

    total_video_dur = sum(s["video_duration"] for s in scene_info)
    if not quiet:
        print(f"[TTS-Measure] Done. Total video duration: {total_video_dur}s "
              f"({num_scenes} scenes, variable duration)")

    # Cleanup individual clips (scene audio files are kept)
    for p in clip_paths:
        try:
            Path(p).unlink()
        except Exception:
            pass

    return scene_info, srt_segments


def merge_tts_audio(video_path: str, audio_path: str, output_path: str, *,
                    quiet: bool = False) -> str:
    """Merge TTS audio with video, replacing original audio. Returns output path."""
    ffmpeg_bin = _find_ffmpeg()
    if not ffmpeg_bin:
        print("ERROR: ffmpeg not found, cannot merge TTS audio.", file=sys.stderr)
        return video_path

    if not quiet:
        print(f"\n[TTS] Merging narration audio with video...")

    cmd = [
        ffmpeg_bin, "-y",
        "-i", video_path,
        "-i", audio_path,
        "-map", "0:v",
        "-map", "1:a",
        "-c:v", "copy",
        "-shortest",
        output_path,
    ]
    result = subprocess.run(cmd, capture_output=True, timeout=300)
    if result.returncode != 0:
        stderr_text = result.stderr.decode("utf-8", errors="replace")
        print(f"WARNING: TTS audio merge failed: {stderr_text[-500:]}", file=sys.stderr)
        return video_path

    size_mb = Path(output_path).stat().st_size / (1024 * 1024)
    if not quiet:
        print(f"  Merged: {output_path} ({size_mb:.1f} MB)")
    return output_path


# ──────────────────────────────────────────────
# Batch generation
# ──────────────────────────────────────────────

def batch_generate(api_key: str, prompts: list[str] | None = None, *,
                   duration: int = 15, ratio: str = "16:9",
                   output_dir: str = ".", prefix: str = "seg",
                   generate_audio: bool = True,
                   concat: bool = False, srt_path: str | None = None,
                   quiet: bool = False,
                   # Image-first mode params
                   image_first: bool = False,
                   scenes: list[dict] | None = None,
                   style_prefix: str = "",
                   tts_audio_path: str | None = None,
                   do_tts: bool = False,
                   tts_texts: list[str] | None = None) -> list[str]:
    """Generate multiple video segments in parallel.

    Text-to-video mode (default): pass `prompts` list.
    Image-first mode: pass `scenes` list with image_prompt + animation_prompt per scene.

    Returns list of output paths (segment videos + final concat video if concat=True).
    """
    import concurrent.futures

    output_dir_path = Path(output_dir)
    output_dir_path.mkdir(parents=True, exist_ok=True)

    # ── Image-first mode ──
    if image_first:
        if not scenes:
            print("ERROR: Image-first mode requires 'scenes' in batch config.", file=sys.stderr)
            sys.exit(1)

        seedream_key = get_api_key("seedream")
        seedance_key = get_api_key("seedance")
        n = len(scenes)

        # Map video ratio to Seedream image size for correct aspect ratio
        ratio_to_img_size = {
            "16:9": "1792x1024",
            "9:16": "1024x1792",
            "1:1": "1024x1024",
        }
        img_size = ratio_to_img_size.get(ratio, "1792x1024")

        # Phase 1: Generate all key-frame images in parallel
        if not quiet:
            print(f"[Image-First] Phase 1/3: Generating {n} key-frame images (size={img_size})...")

        image_urls = [None] * n
        with concurrent.futures.ThreadPoolExecutor(max_workers=n) as executor:
            future_to_idx = {}
            for i, scene in enumerate(scenes):
                full_prompt = f"{style_prefix}{scene['image_prompt']}" if style_prefix else scene["image_prompt"]
                future_to_idx[executor.submit(generate_image, seedream_key, full_prompt, size=img_size, quiet=True)] = i
            for f in concurrent.futures.as_completed(future_to_idx):
                idx = future_to_idx[f]
                try:
                    image_urls[idx] = f.result()
                    if not quiet:
                        done = sum(1 for u in image_urls if u is not None)
                        print(f"[Image-First] Image {idx+1}/{n} generated ({done}/{n} done)")
                except Exception as e:
                    print(f"ERROR: Image {idx+1} failed: {e}", file=sys.stderr)
                    sys.exit(1)

        # Phase 1.5: Download images locally (for archival / debugging) — in parallel
        if not quiet:
            print(f"[Image-First] Downloading {n} images...")
        image_paths = [None] * n
        with concurrent.futures.ThreadPoolExecutor(max_workers=n) as executor:
            future_to_idx = {}
            for i, img_url in enumerate(image_urls):
                img_path = str(output_dir_path / f"{prefix}_frame_{i+1}.png")
                future_to_idx[executor.submit(download_image, img_url, img_path, quiet=True)] = i
            for f in concurrent.futures.as_completed(future_to_idx):
                idx = future_to_idx[f]
                try:
                    image_paths[idx] = f.result()
                    if not quiet:
                        done = sum(1 for p in image_paths if p is not None)
                        print(f"[Image-First] Image {idx+1}/{n} downloaded ({done}/{n} done)")
                except Exception as e:
                    print(f"ERROR: Image {idx+1} download failed: {e}", file=sys.stderr)
                    sys.exit(1)

        # Phase 1.6: TTS-first — generate voiceover BEFORE video to drive durations
        scene_audio_info = None
        generated_srt_path = None
        if do_tts:
            if tts_texts and len(tts_texts) == n:
                # Audio-first workflow: TTS determines video timing
                scene_audio_info, _, generated_srt_path = _generate_tts_audio_first(
                    tts_texts, output_dir, quiet=quiet,
                )
                scene_video_durations = [s["video_duration"] for s in scene_audio_info]
                # Use generated SRT for subtitle burning (overrides any pre-existing SRT)
                if generated_srt_path:
                    srt_path = generated_srt_path
            elif srt_path:
                # Fallback: old workflow using pre-existing SRT
                scene_audio_info, _ = _generate_tts_measure_scenes(
                    srt_path, output_dir, n, quiet=quiet,
                )
                scene_video_durations = [s["video_duration"] for s in scene_audio_info]
            else:
                print("ERROR: --tts requires either tts_texts or --srt.", file=sys.stderr)
                sys.exit(1)
        else:
            scene_video_durations = [5] * n

        # Phase 2: Submit all image-to-video tasks (variable duration per scene)
        if not quiet:
            print(f"\n[Image-First] Phase 2/3: Submitting {n} image-to-video tasks...")

        task_ids = [None] * n
        with concurrent.futures.ThreadPoolExecutor(max_workers=n) as executor:
            future_to_idx = {}
            for i, scene in enumerate(scenes):
                animation_prompt = scene.get("animation_prompt", "")
                if style_prefix:
                    animation_prompt = f"{style_prefix} {animation_prompt}" if animation_prompt else style_prefix
                scene_dur = scene_video_durations[i]
                future_to_idx[executor.submit(
                    submit_task_img2vid, seedance_key, image_urls[i], animation_prompt,
                    duration=scene_dur, ratio=ratio,
                    generate_audio=generate_audio, quiet=True,
                )] = i
            for f in concurrent.futures.as_completed(future_to_idx):
                idx = future_to_idx[f]
                try:
                    task_ids[idx] = f.result()
                    if not quiet:
                        done = sum(1 for t in task_ids if t is not None)
                        print(f"[Image-First] Video task {idx+1}/{n} submitted ({done}/{n} done)")
                except Exception as e:
                    print(f"ERROR: img2vid task {idx+1} submission failed: {e}", file=sys.stderr)
                    sys.exit(1)

        if not quiet:
            print(f"[Image-First] All {len(task_ids)} tasks submitted. Polling concurrently...")

        # Phase 2.5: Poll all tasks concurrently
        results = [None] * len(task_ids)
        with concurrent.futures.ThreadPoolExecutor(max_workers=len(task_ids)) as executor:
            future_to_idx = {}
            for i, tid in enumerate(task_ids):
                future_to_idx[executor.submit(poll_task, seedance_key, tid, quiet=True)] = i
            for f in concurrent.futures.as_completed(future_to_idx):
                idx = future_to_idx[f]
                results[idx] = f.result()
                if not quiet:
                    done = sum(1 for r in results if r is not None)
                    print(f"[Image-First] Segment {idx+1}/{len(task_ids)} done ({done}/{len(task_ids)} total)")

        # Phase 3: Download all videos
        if not quiet:
            print(f"[Image-First] Phase 3/3: Downloading {len(results)} videos...")
        output_paths = []
        with concurrent.futures.ThreadPoolExecutor(max_workers=len(results)) as executor:
            futures = []
            for i, data in enumerate(results):
                out_path = str(output_dir_path / f"{prefix}_{i+1}.mp4")
                futures.append(executor.submit(download_video, data, out_path, quiet=True))
            for f in concurrent.futures.as_completed(futures):
                output_paths.append(f.result())

        output_paths.sort(key=_natural_sort_key)

        if not quiet:
            for p in output_paths:
                size = Path(p).stat().st_size / (1024 * 1024)
                print(f"  {Path(p).name}: {size:.1f} MB")

        # Handle audio overflow: extend videos where TTS audio > video duration
        if scene_audio_info:
            if not quiet:
                print(f"\n[Overflow] Checking for audio overflow...")
            _handle_audio_overflow(output_paths, scene_audio_info, output_dir_path, prefix, quiet=quiet)

            # Regenerate SRT after audio speedup so timestamps match actual audio
            if generated_srt_path:
                if not quiet:
                    print(f"\n[SRT] Regenerating subtitles with post-speedup timings...")
                _, srt_path = _build_srt_from_scene_info(
                    scene_audio_info, output_dir, prefix=prefix, quiet=quiet,
                )

        # Concatenate + burn subtitles (reuse same logic)
        return _concat_and_subtitle(output_paths, output_dir_path, prefix, concat, srt_path, quiet,
                                    tts_audio_path=tts_audio_path,
                                    scene_audio_info=scene_audio_info)

    # ── Text-to-video mode (original) ──
    if not prompts:
        print("ERROR: Text-to-video mode requires 'prompts' in batch config.", file=sys.stderr)
        sys.exit(1)

    # Step 1: Submit all tasks
    if not quiet:
        print(f"[Batch] Submitting {len(prompts)} tasks...")
    task_ids = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(prompts)) as executor:
        futures = []
        for i, prompt in enumerate(prompts):
            full_prompt = f"{style_prefix} {prompt}" if style_prefix else prompt
            out_path = str(output_dir_path / f"{prefix}_{i+1}.mp4")
            futures.append(executor.submit(submit_task, api_key, full_prompt,
                                           duration=duration, ratio=ratio,
                                           generate_audio=generate_audio, quiet=True))
        for f in concurrent.futures.as_completed(futures):
            task_ids.append(f.result())

    if not quiet:
        print(f"[Batch] All {len(task_ids)} tasks submitted. Polling concurrently...")

    # Step 2: Poll all tasks concurrently
    results = [None] * len(task_ids)
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(task_ids)) as executor:
        future_to_idx = {}
        for i, tid in enumerate(task_ids):
            future_to_idx[executor.submit(poll_task, api_key, tid, quiet=True)] = i
        for f in concurrent.futures.as_completed(future_to_idx):
            idx = future_to_idx[f]
            results[idx] = f.result()
            if not quiet:
                done = sum(1 for r in results if r is not None)
                print(f"[Batch] Segment {idx+1}/{len(task_ids)} done ({done}/{len(task_ids)} total)")

    # Step 3: Download all videos
    if not quiet:
        print(f"[Batch] Downloading {len(results)} videos...")
    output_paths = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(results)) as executor:
        futures = []
        for i, data in enumerate(results):
            out_path = str(output_dir_path / f"{prefix}_{i+1}.mp4")
            futures.append(executor.submit(download_video, data, out_path, quiet=True))
        for f in concurrent.futures.as_completed(futures):
            output_paths.append(f.result())

    # Sort by segment number (natural sort: pcb_1 < pcb_2 < pcb_10)
    output_paths.sort(key=_natural_sort_key)

    if not quiet:
        for p in output_paths:
            size = Path(p).stat().st_size / (1024 * 1024)
            print(f"  {Path(p).name}: {size:.1f} MB")

    # Concatenate + burn subtitles
    return _concat_and_subtitle(output_paths, output_dir_path, prefix, concat, srt_path, quiet,
                                tts_audio_path=tts_audio_path)


def _is_ascii_safe(path_str: str) -> bool:
    """Check if a path contains only ASCII characters (safe for ffmpeg on Windows)."""
    try:
        path_str.encode("ascii")
        return True
    except UnicodeEncodeError:
        return False


def _concat_and_subtitle(output_paths: list[str], output_dir_path: Path, prefix: str,
                         concat: bool, srt_path: str | None, quiet: bool,
                         *, tts_audio_path: str | None = None,
                         scene_audio_info: list[dict] | None = None) -> list[str]:
    """Concatenate segments, merge TTS audio, and burn subtitles. Shared by both modes.

    scene_audio_info: list of dicts with audio_path/raw_duration/video_duration per scene.
    When provided, per-scene audio is padded with silence to match video duration,
    then concatenated into a single audio track.
    """
    has_work = tts_audio_path or srt_path or scene_audio_info

    if not (concat and len(output_paths) > 1):
        # Single segment (or no concat)
        if not (concat and has_work):
            return output_paths

        video_file = Path(output_paths[0])

        # Single segment with TTS
        if tts_audio_path and len(output_paths) == 1:
            temp_video = str(output_dir_path / f"{prefix}_tts_temp.mp4")
            merged = merge_tts_audio(output_paths[0], tts_audio_path, temp_video, quiet=quiet)
            if srt_path:
                video_path = burn_subtitles(merged, srt_path, quiet=quiet)
                if merged != output_paths[0] and Path(merged).exists():
                    try:
                        Path(merged).unlink()
                    except Exception:
                        pass
                return output_paths + [video_path]
            else:
                # No subtitles — rename TTS merged to _full
                final = str(output_dir_path / f"{prefix}_full.mp4")
                shutil.move(merged, final)
                return output_paths + [final]

        # Single segment with subtitles only (no TTS)
        if srt_path and len(output_paths) == 1:
            video_path = burn_subtitles(output_paths[0], srt_path, quiet=quiet)
            return output_paths + [video_path]

        return output_paths

    # Multi-segment concatenation
    if not quiet:
        print(f"\n[Batch] Concatenating {len(output_paths)} segments...")

    ffmpeg_bin = _find_ffmpeg()
    if not ffmpeg_bin:
        print("ERROR: ffmpeg not found, cannot concatenate.", file=sys.stderr)
        return output_paths

    # Use ASCII-only temp dir for concat — only if paths contain non-ASCII chars
    import tempfile
    all_ascii = all(_is_ascii_safe(p) for p in output_paths)
    work_dir = None
    temp_segs = output_paths  # default: use original paths directly

    if not all_ascii:
        ascii_parents = [r"C:\Temp", os.path.dirname(os.path.abspath(__file__))]
        for parent in ascii_parents:
            try:
                os.makedirs(parent, exist_ok=True)
                work_dir = tempfile.mkdtemp(prefix="batch_concat_", dir=parent)
                break
            except Exception:
                continue
        if work_dir is None:
            work_dir = tempfile.mkdtemp(prefix="batch_concat_")

        if not quiet:
            print(f"  Copying segments to ASCII-safe temp dir...")
        temp_segs = []
        for p in output_paths:
            dst = Path(work_dir) / Path(p).name
            shutil.copy2(p, dst)
            temp_segs.append(str(dst))

    try:
        concat_list_path = Path(work_dir) / "concat_list.txt" if work_dir else output_dir_path / "concat_list.txt"
        with open(concat_list_path, "w") as f:
            for seg in temp_segs:
                f.write(f"file '{Path(seg).as_posix()}'\n")

        concat_output = str(output_dir_path / f"{prefix}_full.mp4")
        cmd = [ffmpeg_bin, "-y", "-f", "concat", "-safe", "0",
               "-i", str(concat_list_path), "-c", "copy", concat_output]
        result = subprocess.run(cmd, capture_output=True, timeout=300)

        if result.returncode != 0:
            if not quiet:
                print("  Stream copy failed, retrying with re-encode...")
            cmd2 = [ffmpeg_bin, "-y", "-f", "concat", "-safe", "0",
                    "-i", str(concat_list_path), "-c:v", "libx264", "-c:a", "aac", concat_output]
            subprocess.run(cmd2, capture_output=True, check=True, timeout=600)

        if not quiet:
            size = Path(concat_output).stat().st_size / (1024 * 1024)
            print(f"  Concatenated: {concat_output} ({size:.1f} MB)")

        # Build final audio from per-scene TTS (pad each scene to match video duration)
        if scene_audio_info:
            if not quiet:
                print(f"\n[Audio] Building final audio from {len(scene_audio_info)} scene tracks...")
            padded_paths = []
            for si, info in enumerate(scene_audio_info):
                if info["audio_path"] is None or not Path(info["audio_path"]).exists():
                    # No audio for this scene — generate full silence
                    sil_path = str(output_dir_path / f"_pad_scene{si+1}.mp3")
                    _generate_silence(sil_path, info["video_duration"], quiet=quiet)
                    padded_paths.append(sil_path)
                    continue
                raw_dur = info["raw_duration"]
                target_dur = info["video_duration"]
                pad_dur = target_dur - raw_dur
                if pad_dur > 0.05:
                    # Pad with trailing silence
                    padded = str(output_dir_path / f"_pad_scene{si+1}.mp3")
                    pad_list = output_dir_path / f"_pad_list_{si+1}.txt"
                    with open(pad_list, "w") as f:
                        f.write(f"file '{Path(info['audio_path']).name}'\n")
                        sil = str(output_dir_path / f"_pad_sil_{si+1}.mp3")
                        _generate_silence(sil, pad_dur, quiet=quiet)
                        f.write(f"file '{Path(sil).name}'\n")
                    cmd = [ffmpeg_bin, "-y", "-f", "concat", "-safe", "0",
                           "-i", str(pad_list),
                           "-c:a", "libmp3lame", "-b:a", "128k", padded]
                    subprocess.run(cmd, capture_output=True, timeout=60, cwd=str(output_dir_path))
                    try:
                        pad_list.unlink(missing_ok=True)
                    except Exception:
                        pass
                    padded_paths.append(padded)
                else:
                    padded_paths.append(info["audio_path"])

            # Concat all padded scene audios
            final_audio = str(output_dir_path / f"{prefix}_narration.mp3")
            audio_concat_list = output_dir_path / "_audio_concat.txt"
            with open(audio_concat_list, "w") as f:
                for pp in padded_paths:
                    f.write(f"file '{Path(pp).name}'\n")
            cmd = [ffmpeg_bin, "-y", "-f", "concat", "-safe", "0",
                   "-i", str(audio_concat_list),
                   "-c:a", "libmp3lame", "-b:a", "128k", final_audio]
            r = subprocess.run(cmd, capture_output=True, timeout=120, cwd=str(output_dir_path))
            try:
                audio_concat_list.unlink(missing_ok=True)
            except Exception:
                pass
            if r.returncode != 0:
                print(f"ERROR: Scene audio concat failed", file=sys.stderr)
            else:
                tts_audio_path = final_audio  # use this for merge_tts_audio below
                if not quiet:
                    total_dur = sum(s["video_duration"] for s in scene_audio_info)
                    print(f"  Final audio: {final_audio} (total {total_dur}s)")

        # Merge TTS audio if provided
        if tts_audio_path:
            tts_output = str(output_dir_path / f"{prefix}_tts.mp4")
            merged = merge_tts_audio(concat_output, tts_audio_path, tts_output, quiet=quiet)
            if merged != concat_output:
                concat_output = merged  # use TTS-merged video for subtitle burning

        # Burn subtitles if requested
        if srt_path:
            video_path = burn_subtitles(concat_output, srt_path, quiet=quiet)
            if not quiet:
                print(f"[Batch] Done! Final video: {video_path}")
            return output_paths + [video_path]
        else:
            return output_paths + [concat_output]
    finally:
        if work_dir:
            shutil.rmtree(work_dir, ignore_errors=True)
        else:
            try:
                concat_list_path.unlink(missing_ok=True)
            except Exception:
                pass


def _find_ffmpeg() -> str | None:
    """Find ffmpeg binary — check PATH first, then imageio_ffmpeg."""
    path = shutil.which("ffmpeg")
    if path:
        return path
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def _parse_srt(srt_path: str) -> list[dict]:
    """Parse an SRT file into a list of {start, end, text} dicts."""
    import re
    content = Path(srt_path).read_text(encoding="utf-8")
    segments = []
    blocks = re.split(r"\n\n+", content.strip())
    for block in blocks:
        lines = block.strip().split("\n")
        if len(lines) < 3:
            continue
        time_match = re.match(
            r"(\d+):(\d+):(\d+)[,.](\d+)\s*-->\s*(\d+):(\d+):(\d+)[,.](\d+)",
            lines[1],
        )
        if not time_match:
            continue
        g = time_match.groups()
        start = int(g[0]) * 3600 + int(g[1]) * 60 + int(g[2]) + int(g[3]) / 1000
        end = int(g[4]) * 3600 + int(g[5]) * 60 + int(g[6]) + int(g[7]) / 1000
        text = " ".join(line.strip() for line in lines[2:] if line.strip())
        segments.append({"start": start, "end": end, "text": text})
    return segments


def burn_subtitles(video_path: str, srt_path: str, *, quiet: bool = False) -> str:
    """Burn SRT subtitles into the video using ffmpeg drawtext. Returns the output path."""
    ffmpeg_bin = _find_ffmpeg()
    if not ffmpeg_bin:
        if not quiet:
            print("WARNING: ffmpeg not found. Skipping subtitle burn.", file=sys.stderr)
            print("  Install ffmpeg or imageio-ffmpeg to enable subtitle overlay.", file=sys.stderr)
        return video_path

    srt_file = Path(srt_path)
    if not srt_file.exists():
        if not quiet:
            print(f"WARNING: SRT file not found: {srt_path}. Skipping subtitle burn.", file=sys.stderr)
        return video_path

    video_file = Path(video_path)

    # Use a temp dir with ASCII-only path to avoid ffmpeg path issues on Windows
    import tempfile
    video_is_ascii = _is_ascii_safe(video_path)

    # Always need an ASCII-safe temp dir for text files + temp output
    ascii_parents = [r"C:\Temp", os.path.dirname(os.path.abspath(__file__))]
    work_dir = None
    for parent in ascii_parents:
        try:
            os.makedirs(parent, exist_ok=True)
            work_dir = tempfile.mkdtemp(prefix="subs_", dir=parent)
            break
        except Exception:
            continue
    if work_dir is None:
        work_dir = tempfile.mkdtemp(prefix="subs_")
    try:
        temp_output = Path(work_dir) / "output.mp4"

        if video_is_ascii:
            clean_video = video_file  # read directly from original path
        else:
            clean_video = Path(work_dir) / "input.mp4"
            shutil.copy2(video_file, clean_video)

        if not quiet:
            print(f"\n[4/4] Burning subtitles into video...")
            print(f"  SRT: {srt_file.resolve()}")

        # Parse SRT into segments
        segments = _parse_srt(srt_path)
        if not segments:
            if not quiet:
                print("  WARNING: No subtitle segments parsed. Skipping.", file=sys.stderr)
            return video_path

        # Write each segment's text to a numbered text file (avoids escaping issues)
        for i, seg in enumerate(segments):
            txt_path = Path(work_dir) / f"seg{i}.txt"
            txt_path.write_text(seg["text"], encoding="utf-8")

        # Build drawtext filter chain — one filter per segment
        # Split into batches of 10 to avoid ffmpeg filter chain length limits
        BATCH_SIZE = 10
        # fontfile: C\: tells ffmpeg the colon is part of the path, not a separator
        fontfile_val = "C\\:/Windows/Fonts/msyh.ttc"
        batches = []
        for b in range(0, len(segments), BATCH_SIZE):
            batch_segs = segments[b:b + BATCH_SIZE]
            filters = []
            for j, seg in enumerate(batch_segs):
                idx = b + j
                txt_posix = (Path(work_dir) / f"seg{idx}.txt").as_posix()
                txt_escaped = txt_posix.replace("\\", "/").replace(":", "\\:")
                ft = (
                    f"drawtext=textfile='{txt_escaped}'"
                    f":fontsize=22:fontcolor=white"
                    f":borderw=2:bordercolor=black"
                    f":x=(w-text_w)/2:y=h-text_h-40"
                    f":fontfile='{fontfile_val}'"
                    f":enable='gte(t\\,{seg['start']})*lte(t\\,{seg['end']})'"
                )
                filters.append(ft)
            batches.append(",".join(filters))

        # Run one ffmpeg pass per batch, chaining outputs
        input_video = clean_video
        for batch_idx, vf in enumerate(batches):
            batch_output = Path(work_dir) / f"batch{batch_idx}.mp4"
            cmd = [
                ffmpeg_bin, "-y",
                "-i", str(input_video),
                "-vf", vf,
                "-c:a", "copy",
                "-preset", "ultrafast",
                str(batch_output),
            ]
            if not quiet:
                print(f"  Pass {batch_idx + 1}/{len(batches)}: burning {min(BATCH_SIZE, len(segments) - batch_idx * BATCH_SIZE)} subtitle entries...")
            result = subprocess.run(cmd, capture_output=True, timeout=300)
            if result.returncode != 0:
                stderr_text = result.stderr.decode("utf-8", errors="replace")
                print(f"WARNING: ffmpeg drawtext pass {batch_idx + 1} failed: {stderr_text[-500:]}", file=sys.stderr)
                print("  Original video (without subtitles) is kept.", file=sys.stderr)
                return video_path
            input_video = batch_output  # next pass reads from this output

        # Move final output to replace original
        shutil.move(str(input_video), str(video_file))
        size_mb = video_file.stat().st_size / (1024 * 1024)
        if not quiet:
            print(f"  Subtitles burned in ({len(batches)} passes). Output: {video_file.resolve()} ({size_mb:.1f} MB)")
        return str(video_file.resolve())

    except subprocess.TimeoutExpired:
        print("WARNING: ffmpeg timed out after 300s.", file=sys.stderr)
        return video_path
    except Exception as e:
        print(f"WARNING: Unexpected error during subtitle burn: {e}", file=sys.stderr)
        return video_path
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate knowledge video via Doubao Seedance API")
    parser.add_argument("--prompt", "-p", help="Video generation prompt (visual description)")
    parser.add_argument("--output", "-o", default="knowledge_video.mp4", help="Output video file path")
    parser.add_argument("--duration", "-d", type=int, default=10, help="Video duration in seconds (5/10/15)")
    parser.add_argument("--ratio", "-r", default="16:9", choices=["16:9", "9:16", "1:1"], help="Video aspect ratio")
    parser.add_argument("--srt", "-s", help="Path to SRT subtitle file — will be burned into video via ffmpeg")
    parser.add_argument("--no-audio", action="store_true", help="Disable audio generation")
    parser.add_argument("--task-id", "-t", help="Resume polling for an existing task ID")
    parser.add_argument("--json", action="store_true", help="Output result as JSON")
    parser.add_argument("--quiet", "-q", action="store_true", help="Minimal output — only show progress bar and final video path")
    parser.add_argument("--batch", "-b", help="JSON file with batch config (text-to-video or image-first)")
    parser.add_argument("--concat", action="store_true", help="(Batch mode) Auto-concatenate all segments into one video")
    parser.add_argument("--output-dir", default=".", help="(Batch mode) Output directory for segment files")
    parser.add_argument("--prefix", default="seg", help="(Batch mode) Filename prefix for segments")
    parser.add_argument("--image-first", action="store_true",
                        help="Use image-first mode: generate key-frame images (Seedream) then animate (Seedance img2vid)")
    parser.add_argument("--style-prefix", default="", help="Style prefix prepended to all prompts for visual consistency")
    parser.add_argument("--tts", action="store_true",
                        help="Generate TTS female narration from SRT text and merge into video (requires --srt)")
    args = parser.parse_args()

    if not args.task_id and not args.prompt and not args.batch:
        parser.error("Either --prompt, --task-id, or --batch is required")

    # Ensure API keys are configured (prompts user on first run)
    ensure_api_keys()

    quiet = args.quiet
    api_key = get_api_key("seedance")

    # Batch mode
    if args.batch:
        batch_config = json.loads(Path(args.batch).read_text(encoding="utf-8"))
        image_first = args.image_first or batch_config.get("image_first", False)
        style_prefix = args.style_prefix or batch_config.get("style_prefix", "")

        # Generate TTS audio if requested
        tts_audio_path = None
        if image_first:
            # Image-first mode: TTS is handled inside batch_generate (audio-driven duration)
            # tts_texts can come from batch config's per-scene "tts_text" field
            # No pre-existing --srt needed — SRT is auto-generated from TTS timing
            pass
        else:
            # Text-to-video mode: pre-generate TTS with fixed durations
            if args.tts and args.srt:
                tts_output = str(Path(args.output_dir) / f"{args.prefix}_narration.mp3")
                _num_scenes = len(batch_config.get("prompts", []))
                _video_dur = _num_scenes * 5
                tts_audio_path = generate_tts_audio(
                    args.srt, tts_output, quiet=quiet,
                    num_scenes=_num_scenes, video_duration=_video_dur,
                )
            elif args.tts and not args.srt:
                print("WARNING: --tts requires --srt. Skipping TTS.", file=sys.stderr)

        if image_first:
            # Image-first mode
            scenes = batch_config.get("scenes", [])
            if not scenes:
                print("ERROR: Image-first mode requires 'scenes' array in batch config.", file=sys.stderr)
                sys.exit(1)

            # Extract tts_texts from scenes (audio-first workflow)
            tts_texts = None
            if args.tts:
                tts_texts = [scene.get("tts_text", "") for scene in scenes]
                if not any(tts_texts):
                    # Fallback: try "narration" field
                    tts_texts = [scene.get("narration", "") for scene in scenes]
                if not any(tts_texts):
                    print("ERROR: --tts requires each scene to have 'tts_text' field in batch config.",
                          file=sys.stderr)
                    sys.exit(1)

            paths = batch_generate(
                api_key, prompts=None,
                duration=5, ratio=batch_config.get("ratio", args.ratio),
                output_dir=args.output_dir, prefix=args.prefix,
                generate_audio=not args.no_audio,
                concat=args.concat, srt_path=args.srt,
                quiet=quiet,
                image_first=True, scenes=scenes, style_prefix=style_prefix,
                do_tts=args.tts,
                tts_texts=tts_texts,
            )
        else:
            # Text-to-video mode (original)
            prompts = batch_config["prompts"]
            duration = batch_config.get("duration", args.duration)
            ratio = batch_config.get("ratio", args.ratio)
            paths = batch_generate(
                api_key, prompts,
                duration=duration, ratio=ratio,
                output_dir=args.output_dir, prefix=args.prefix,
                generate_audio=not args.no_audio,
                concat=args.concat, srt_path=args.srt,
                quiet=quiet,
                style_prefix=style_prefix,
                tts_audio_path=tts_audio_path,
            )

        if args.json:
            print(json.dumps({"video_paths": paths, "status": "succeeded"}, indent=2, ensure_ascii=False))
        else:
            if quiet:
                for p in paths:
                    print(p)
            else:
                print(f"\nDone! {len(paths)} file(s) generated.")
        return 0

    # Single mode

    if args.task_id:
        task_id = args.task_id
        if not quiet:
            print(f"Resuming polling for task: {task_id}")
    else:
        task_id = submit_task(
            api_key,
            args.prompt,
            duration=args.duration,
            ratio=args.ratio,
            generate_audio=not args.no_audio,
            quiet=quiet,
        )

    result = poll_task(api_key, task_id, quiet=quiet)
    video_path = download_video(result, args.output, quiet=quiet)

    # Generate and merge TTS audio if requested
    tts_merged = False
    if args.tts and args.srt:
        tts_audio = str(Path(video_path).with_suffix(".mp3"))
        audio_path = generate_tts_audio(args.srt, tts_audio, quiet=quiet)
        tts_output = str(Path(video_path).with_stem(Path(video_path).stem + "_tts"))
        video_path = merge_tts_audio(video_path, audio_path, tts_output, quiet=quiet)
        tts_merged = True
    elif args.tts and not args.srt:
        print("WARNING: --tts requires --srt. Skipping TTS.", file=sys.stderr)

    # Burn subtitles if SRT file is provided
    subtitles_burned = False
    if args.srt:
        video_path = burn_subtitles(video_path, args.srt, quiet=quiet)
        subtitles_burned = True

    if args.json:
        print(json.dumps({
            "task_id": task_id,
            "video_path": video_path,
            "subtitles": subtitles_burned,
            "tts": tts_merged,
            "status": "succeeded",
        }, indent=2, ensure_ascii=False))
    else:
        # In quiet mode, only print the video path — nothing else
        if quiet:
            print(video_path)
        else:
            sub_info = " (with subtitles)" if subtitles_burned else ""
            print(f"\nDone! Video saved to: {video_path}{sub_info}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
