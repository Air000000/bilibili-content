#!/usr/bin/env python3
"""
fetch_audio_playurl.py — Download Bilibili video audio via playurl API.

Downloads as .m4s, then converts to 16kHz mono .wav via ffmpeg.
Supports --page N for multi-P videos.
"""

import os, sys, json, re, subprocess, requests
from pathlib import Path

try:
    from dotenv import load_dotenv
    for env_candidate in [
        Path(__file__).resolve().parent.parent.parent.parent / '.env',
        Path(__file__).resolve().parent.parent / '.env',
        Path(os.environ.get('HERMES_HOME', '')) / '.env',
        Path.home() / '.hermes' / '.env',
    ]:
        if env_candidate.exists():
            load_dotenv(env_candidate)
            break
except ImportError:
    pass

OUT_DIR = Path(os.environ.get('WHISPER_TEMP', '~/.hermes/whisper/temp'))
os.makedirs(OUT_DIR, exist_ok=True)


def extract_bvid(input_str):
    if re.match(r'^BV[a-zA-Z0-9]+$', input_str.strip()):
        return input_str.strip()
    m = re.search(r'BV[a-zA-Z0-9]+', input_str)
    return m.group(0) if m else None


def err(phase, detail):
    print(json.dumps({"status": "error", "phase": phase, "detail": str(detail)}, ensure_ascii=False))
    sys.exit(1)


def main():
    if len(sys.argv) < 2:
        err("args", "用法: python fetch_audio_playurl.py <BV号或URL> [--page N]")

    bvid = extract_bvid(sys.argv[1])
    if not bvid:
        err("extract", "无法提取 BV 号")

    page_num = None
    for i, a in enumerate(sys.argv):
        if a == '--page' and i + 1 < len(sys.argv):
            page_num = int(sys.argv[i + 1])

    cookies = {}
    sess = os.environ.get('BILIBILI_SESSDATA') or ''
    jct = os.environ.get('BILIBILI_BILI_JCT') or ''
    uid = os.environ.get('BILIBILI_DEDE_USERID') or ''
    if sess and jct:
        cookies = {'SESSDATA': sess, 'bili_jct': jct, 'DedeUserID': uid}
    else:
        err("cookie", "Bilibili cookies 未配置")

    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
        'Accept-Encoding': 'identity',
        'Referer': f'https://www.bilibili.com/video/{bvid}',
    }

    # Fetch video info
    try:
        r = requests.get(f'https://api.bilibili.com/x/web-interface/view?bvid={bvid}',
                         cookies=cookies, headers=headers, timeout=10)
        data = r.json()
        if data.get('code') != 0:
            err("video_info", f'API {data.get("code")}: {data.get("message", "")}')
        title = data['data'].get('title', '')
        pages = data['data'].get('pages', [])
    except Exception as e:
        err("video_info", str(e))

    # Multi-P: require --page
    if len(pages) > 1 and page_num is None:
        err("page_selection",
            f"该视频有 {len(pages)} 个分P，请使用 --page N 参数指定要下载的分P。可用页码: {[p['page'] for p in pages[:10]]}")

    # Select CID
    try:
        if page_num is not None:
            selected = None
            for p in pages:
                if p['page'] == page_num:
                    selected = p
                    break
            if selected is None:
                err("video_info", f"未找到第 {page_num} P")
            cid = selected['cid']
        else:
            cid = data['data']['cid']
    except Exception as e:
        err("video_info", str(e))

    # Get playurl
    try:
        r2 = requests.get(
            f'https://api.bilibili.com/x/player/playurl?bvid={bvid}&cid={cid}&fnver=0&fnval=4048&platform=web',
            cookies=cookies, headers=headers, timeout=10
        )
        play = r2.json()
        if play.get('code') != 0:
            err("playurl", f'API {play.get("code")}: {play.get("message", "")}')
        audios = play.get('data', {}).get('dash', {}).get('audio', [])
        if not audios:
            err("playurl", "无可用音频流（会员/区域限制）")
        best = max(audios, key=lambda x: x.get('bandwidth', 0))
        audio_url = best['base_url']
        codec = best.get('codecs', 'unknown')
        bandwidth = best.get('bandwidth', 0)
    except Exception as e:
        err("playurl", str(e))

    # Download raw m4s with cookies
    suffix = f"_p{page_num}" if page_num else ""
    raw_path = OUT_DIR / f'{bvid}{suffix}_audio.m4s'
    try:
        r3 = requests.get(audio_url, headers=headers, cookies=cookies, stream=True, timeout=120)
        if r3.status_code != 200:
            err("download", f'HTTP {r3.status_code}')
        total = 0
        with open(raw_path, 'wb') as f:
            for chunk in r3.iter_content(8192):
                if chunk:
                    f.write(chunk)
                    total += len(chunk)
        if total == 0:
            err("download", "文件为空")
    except Exception as e:
        err("download", str(e))

    # Convert to 16kHz mono WAV
    wav_path = OUT_DIR / f'{bvid}{suffix}_audio.wav'
    if os.path.exists(wav_path):
        os.remove(wav_path)
    try:
        ffmpeg_cmd = ['ffmpeg', '-y', '-i', str(raw_path), '-ar', '16000', '-ac', '1', str(wav_path)]
        subprocess.run(ffmpeg_cmd, capture_output=True, text=True, timeout=300)
        if not os.path.exists(wav_path) or os.path.getsize(wav_path) == 0:
            err("ffmpeg", "ffmpeg 转码失败，输出为空")
        result = {"status": "ok", "bvid": bvid, "title": title, "codec": codec,
                  "bandwidth": bandwidth, "size": os.path.getsize(wav_path),
                  "audio_file": str(wav_path)}
        if page_num:
            result["page"] = page_num
        print(json.dumps(result, ensure_ascii=False))
        os.remove(raw_path)
    except FileNotFoundError:
        err("ffmpeg", "ffmpeg 未安装。请运行: winget install ffmpeg")
    except Exception as e:
        result = {"status": "ok", "bvid": bvid, "title": title, "codec": codec,
                  "bandwidth": bandwidth, "size": os.path.getsize(raw_path),
                  "audio_file": str(raw_path),
                  "warning": f"ffmpeg 转码失败，已保存原始 m4s: {e}"}
        if page_num:
            result["page"] = page_num
        print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    main()
