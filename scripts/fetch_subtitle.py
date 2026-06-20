#!/usr/bin/env python3
"""
Bilibili subtitle fetcher.
Usage:
  python fetch_subtitle.py <BV号或URL> [--json] [--text-only] [--page N]
                         [--timestamps] [--language zh,en]

This script only extracts subtitles. Summarization is done by Hermes/AI.
Requires env vars: BILIBILI_SESSDATA, BILIBILI_BILI_JCT, BILIBILI_DEDE_USERID
"""

import os
import re
import sys
import json
import requests

# Try to load .env if python-dotenv is available
try:
    from dotenv import load_dotenv
    dotenv_path = os.path.join(os.path.dirname(__file__) or '.', '..', '..', '..', '.env')
    if os.path.exists(dotenv_path):
        load_dotenv(dotenv_path)
    else:
        hermes_home = os.environ.get('HERMES_HOME') or os.path.expanduser('~/.hermes')
        hermes_env = os.path.join(hermes_home, '.env')
        if os.path.exists(hermes_env):
            load_dotenv(hermes_env)
except ImportError:
    pass

API_HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
    'Accept-Encoding': 'identity',
    'Referer': 'https://www.bilibili.com',
}


def get_cookies():
    """Read Bilibili cookies from environment variables."""
    sessdata = os.environ.get('BILIBILI_SESSDATA') or ''
    bili_jct = os.environ.get('BILIBILI_BILI_JCT') or ''
    dede = os.environ.get('BILIBILI_DEDE_USERID') or ''

    if not sessdata or not bili_jct:
        print(json.dumps({"status": "error", "phase": "cookie", "message": "Bilibili cookies not found. Set BILIBILI_SESSDATA and BILIBILI_BILI_JCT in .env"}))
        sys.exit(1)

    return {
        'SESSDATA': sessdata,
        'bili_jct': bili_jct,
        'DedeUserID': dede,
    }


def extract_bvid(input_str):
    """Extract BV number from URL or raw string."""
    if re.match(r'^BV[a-zA-Z0-9]+$', input_str.strip()):
        return input_str.strip()
    match = re.search(r'BV[a-zA-Z0-9]+', input_str)
    if match:
        return match.group(0)
    print(json.dumps({"status": "error", "phase": "extract", "message": "Could not extract BV number from input"}))
    sys.exit(1)


def format_ts(seconds):
    """Convert seconds to MM:SS or HH:MM:SS format."""
    total = int(seconds)
    h, r = divmod(total, 3600)
    m, s = divmod(r, 60)
    if h > 0:
        return f'{h}:{m:02d}:{s:02d}'
    return f'{m:02d}:{s:02d}'


def get_video_info(bvid, cookies):
    """Get video info: title, duration, pages (for multi-P), CID."""
    resp = requests.get(
        f'https://api.bilibili.com/x/web-interface/view?bvid={bvid}',
        cookies=cookies, headers=API_HEADERS, timeout=10
    )
    data = resp.json()
    if data.get('code') != 0:
        print(json.dumps({"status": "error", "phase": "video_info", "message": data.get("message", "API error")}))
        sys.exit(1)

    v = data['data']
    pages = v.get('pages', [])
    is_multi_p = len(pages) > 1

    return {
        'title': v.get('title', ''),
        'duration': v.get('duration', 0),
        'cid': v.get('cid', 0),
        'is_multi_p': is_multi_p,
        'pages': [
            {
                'page': p.get('page', 0),
                'title': p.get('part', f'P{p.get("page", 0)}'),
                'cid': p.get('cid', 0),
                'duration': p.get('duration', 0),
            }
            for p in pages
        ],
    }


def get_subtitle(bvid, cid, cookies, language_chain=None):
    """
    Get subtitle URL and download subtitle content.
    Tries languages in order if language_chain is given (e.g. ['zh', 'en']).
    """
    resp = requests.get(
        f'https://api.bilibili.com/x/player/v2?bvid={bvid}&cid={cid}',
        cookies=cookies, headers=API_HEADERS, timeout=10
    )
    data = resp.json()
    if data.get('code') != 0:
        return {"has_subtitles": False, "status": "error", "phase": "subtitle_api", "message": data.get("message", "unknown")}

    subs = data.get('data', {}).get('subtitle', {}).get('subtitles', [])
    if not subs:
        return {'has_subtitles': False, 'error': 'no_subtitles'}

    # Language selection: find best match
    selected = subs[0]  # default to first
    if language_chain:
        for lang_code in language_chain:
            for s in subs:
                if lang_code.lower() in s.get('lan', '').lower() or \
                   lang_code.lower() in s.get('lan_doc', '').lower():
                    selected = s
                    break
            else:
                continue
            break

    sub_url = selected.get('subtitle_url', '')
    if not sub_url:
        return {'has_subtitles': False, 'error': 'empty_subtitle_url'}
    if sub_url.startswith('//'):
        sub_url = 'https:' + sub_url
    elif sub_url.startswith('/'):
        base = 'https://' + selected.get('subtitle_url').split('/')[0] if '/' in selected.get('subtitle_url','') else 'https://aisubtitle.hdslb.com'
        sub_url = base + sub_url
    elif not sub_url.startswith('http'):
        sub_url = 'https://aisubtitle.hdslb.com' + ('/' if not sub_url.startswith('/') else '') + sub_url

    if not sub_url.startswith('http'):
        return {'has_subtitles': False, 'error': f'invalid_subtitle_url: {sub_url}'}

    resp2 = requests.get(sub_url, headers=API_HEADERS, timeout=10)
    sub_data = resp2.json()

    body = sub_data.get('body', [])
    text = ' '.join([item.get('content', '') for item in body])

    # Build timestamped text and segments
    segments = []
    for item in body:
        segments.append({
            'start': item.get('from', 0),
            'duration': item.get('to', 0) - item.get('from', 0),
            'text': item.get('content', ''),
        })
    timestamped_lines = [f'{format_ts(s["start"])} {s["text"]}' for s in segments]
    timestamped_text = '\n'.join(timestamped_lines)

    return {
        'has_subtitles': True,
        'language': selected.get('lan_doc', ''),
        'language_code': selected.get('lan', ''),
        'subtitles_count': len(body),
        'text': text,
        'timestamped_text': timestamped_text,
        'segments': segments,
    }


def main():
    if len(sys.argv) < 2:
        print('Usage: python fetch_subtitle.py <BV号或URL> [--json] [--text-only] [--page N] [--timestamps] [--language zh,en]')
        sys.exit(1)

    bvid = extract_bvid(sys.argv[1])
    show_json = '--json' in sys.argv
    text_only = '--text-only' in sys.argv
    show_timestamps = '--timestamps' in sys.argv
    language_chain = None
    page = None

    for i, arg in enumerate(sys.argv):
        if arg == '--page' and i + 1 < len(sys.argv):
            page = int(sys.argv[i + 1])
        if arg == '--language' and i + 1 < len(sys.argv):
            language_chain = [l.strip() for l in sys.argv[i + 1].split(',')]

    cookies = get_cookies()
    info = get_video_info(bvid, cookies)

    # Handle multi-P video
    if info['is_multi_p'] and page is None:
        result = {
            'is_multi_p': True,
            'title': info['title'],
            'pages': [
                {
                    'page': p['page'],
                    'title': p['title'],
                    'duration': f"{p['duration'] // 60}:{p['duration'] % 60:02d}",
                }
                for p in info['pages']
            ],
            'message': '该视频有多个分P，请使用 --page N 参数指定要查看的集数',
        }
        print(json.dumps(result, ensure_ascii=False))
        sys.exit(0)

    # If page specified, use that CID
    cid = info['cid']
    page_title = info['title']
    if page is not None and info['is_multi_p']:
        selected_page = None
        for p in info['pages']:
            if p['page'] == page:
                selected_page = p
                break
        if selected_page is None:
            print(json.dumps({
                "error": "invalid_page",
                "message": f"未找到第 {page} P，请从 pages 列表中选择有效页码",
                "valid_pages": [p["page"] for p in info["pages"]]
            }, ensure_ascii=False))
            sys.exit(1)
        cid = selected_page["cid"]
        page_title = selected_page["title"]

    sub = get_subtitle(bvid, cid, cookies, language_chain)

    if not sub['has_subtitles']:
        # Distinguish "no subtitles at all" from "subtitle URL error"
        subtitle_error = sub.get('error', '')
        if subtitle_error == 'no_subtitles':
            # Genuinely no subtitles or empty URL → suggest Whisper
            result = {
                'has_subtitles': False,
                'title': page_title,
                'message': '该视频没有可用字幕，可尝试安装 Whisper 进行音频转写',
                'need_whisper': True,
            }
        else:
            # Subtitle API/URL error → report as error
            print(json.dumps({
                "status": "error",
                "phase": "subtitle_url",
                "message": subtitle_error
            }, ensure_ascii=False))
            sys.exit(1)
        if show_json:
            print(json.dumps(result, ensure_ascii=False))
        else:
            print(f'📺 {page_title}')
            print('❌ 该视频没有可用字幕。')
            print('💡 如需音频转写，可安装 Whisper：pip install openai-whisper')
        sys.exit(1)

    # Duration
    if page is not None and info['is_multi_p']:
        for p in info['pages']:
            if p['page'] == page:
                duration_m = p['duration'] // 60
                duration_s = p['duration'] % 60
                break
    else:
        duration_m = info['duration'] // 60
        duration_s = info['duration'] % 60

    # Build output text
    output_text = sub['text']
    if show_timestamps:
        output_text = sub['timestamped_text']

    # Save text file
    safe_title = re.sub(r'[\\/:*?"<>|]', '_', page_title)[:50]
    out_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)) or '.', 'output')
    os.makedirs(out_dir, exist_ok=True)
    txt_filename = f'{bvid}_p{page or 1}_{safe_title}.txt'
    txt_path = os.path.join(out_dir, txt_filename)
    with open(txt_path, 'w', encoding='utf-8') as f:
        f.write(f'标题: {page_title}\n')
        f.write(f'时长: {duration_m}分{duration_s}秒\n')
        f.write(f'字幕语言: {sub["language"]}\n')
        f.write(f'字幕条数: {sub["subtitles_count"]}\n')
        f.write('=' * 40 + '\n')
        f.write(output_text)

    # Output
    if show_json:
        result = {
            'has_subtitles': True,
            'bvid': bvid,
            'title': page_title,
            'duration': f'{duration_m}分{duration_s}秒',
            'language': sub['language'],
            'language_code': sub['language_code'],
            'subtitles_count': sub['subtitles_count'],
            'text': sub['text'],
            'text_length': len(sub['text']),
            'text_file': txt_path,
        }
        if show_timestamps:
            result['timestamped_text'] = sub['timestamped_text']
            result['segments'] = sub['segments']
        print(json.dumps(result, ensure_ascii=False))
    elif text_only:
        print(output_text)
    else:
        print(f'📺 {page_title}')
        print(f'⏱ {duration_m}分{duration_s}秒 | 字幕: {sub["language"]} | {sub["subtitles_count"]}条')
        print(f'📝 总字数: {len(sub["text"])}')
        print(f'📄 全文已保存到: {txt_path}')
        if show_timestamps:
            print(f'⏱ 时间戳模式已开启')
        print()
        print('--- 内容预览（前500字）---')
        print((output_text[:500] + '...') if len(output_text) > 500 else output_text)


if __name__ == '__main__':
    main()
