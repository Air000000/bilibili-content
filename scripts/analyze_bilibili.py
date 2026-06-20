#!/usr/bin/env python3
"""
analyze_bilibili.py — Unified entry point for Bilibili video content analysis.

Modes:
  python analyze_bilibili.py <BV号或URL>              # subtitle only + ask if none
  python analyze_bilibili.py <BV> --whisper            # subtitle; if none, transcribe
  python analyze_bilibili.py <BV> --auto               # full auto: subtitle->whisper
  python analyze_bilibili.py <BV> --force-whisper       # always transcribe

Flags:
  --page N                Select multi-P episode
  --language zh,en        Subtitle language fallback chain
  --whisper-language zh   Whisper transcription language (auto = detect)
  --whisper-model small   Whisper model size
  --device cuda           torch device
  --timestamps            Include MM:SS timestamps in output

Env overrides:
  WHISPER_MODEL_DIR, WHISPER_TEMP, WHISPER_MODEL, WHISPER_DEVICE
"""

import os, sys, json, re, subprocess, time
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_DIR = SCRIPT_DIR.parent
OUTPUT_DIR = SKILL_DIR / 'output'
os.makedirs(OUTPUT_DIR, exist_ok=True)

WHISPER_PY = SCRIPT_DIR / 'transcribe_whisper.py'
FETCH_AUDIO_PY = SCRIPT_DIR / 'fetch_audio_playurl.py'
FETCH_SUB_PY = SCRIPT_DIR / 'fetch_subtitle.py'


def eprint(*args, **kwargs):
    print(*args, file=sys.stderr, **kwargs)


def run_script(script_path, *args, timeout=300):
    cmd = [sys.executable, str(script_path)] + list(args)
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    return result.stdout, result.stderr, result.returncode


def save_output(bvid, title, transcript, source_type, metadata):
    safe_title = re.sub(r'[\\/:*?"<>|]', '_', title)[:50]
    base = f'{bvid}_{safe_title}'
    txt_path = OUTPUT_DIR / f'{base}.txt'
    with open(txt_path, 'w', encoding='utf-8') as f:
        f.write(f'标题: {title}\n来源: {source_type}\n')
        f.write('=' * 40 + '\n')
        f.write(transcript)
    metadata['transcript_file'] = str(txt_path)
    meta_path = OUTPUT_DIR / f'{base}.json'
    with open(meta_path, 'w', encoding='utf-8') as f:
        json.dump(metadata, f, ensure_ascii=False, indent=2)
    return txt_path, meta_path




# ── Subtitle verification ──────────────────────────────────────────────
_NON_TECH_KEYWORDS = {
    '吃', '喝', '唱', '歌', '音乐', '旋律', '歌词', '美食', '烧烤', '火锅',
    '炒', '炸', '煮', '烤', '美味', '好吃', '味道', '旅游', '风景', '逛街',
    '恋爱', '分手', '伤心', '哭泣', '眼泪', '思念', '爱你', '想你',
    '♪', '♫', 'music', 'verse', 'chorus',
}
_TECH_KEYWORDS = {
    '代码', '函数', 'API', 'GitHub', 'star', '开源', '项目', '部署',
    '测试', '算法', '框架', '前端', '后端', '代码', '编程', '调试',
    '教程', '课程', '教学', '实战', '案例', '工具', '技能',
}


def extract_keywords(text):
    """Extract meaningful Chinese/English keywords from text."""
    import re
    words = set()
    # Chinese phrases (2+ chars)
    for m in re.finditer(r'[\u4e00-\u9fff]{2,}', text):
        words.add(m.group())
    # English words (3+ chars)
    for m in re.finditer(r'[a-zA-Z]{3,}', text):
        words.add(m.group().lower())
    return words


def title_transcript_overlap_score(title, transcript):
    """Score how well title keywords appear in the transcript. 0 = no overlap, 1 = perfect."""
    title_kw = extract_keywords(title)
    # Filter out generic/short title words
    title_kw = {w for w in title_kw if len(w) >= 2}
    if not title_kw:
        return 1.0  # can't judge
    transcript_head = transcript[:1500].lower()
    matched = sum(1 for kw in title_kw if kw.lower() in transcript_head)
    return matched / len(title_kw)


def check_subtitle_credibility(title, transcript):
    """
    Score-based subtitle credibility check.
    Returns (is_suspicious: bool, reason: str, score: int).
    Score >= 3 → suspicious.
    """
    import re
    score = 0
    reasons = []

    # ── Layer 1: Universal checks (no title needed) ────────────────────

    # 1a. Song lyrics: ♪/♫ symbols
    for sym in ['♪', '♫', '♩', '♬']:
        cnt = transcript.count(sym)
        if cnt > 3:
            score += 3
            reasons.append(f"歌词特征 (♪/♫ 出现 {cnt} 次)")
            break

    # 1b. Short repeated lines (lyric pattern)
    if not any(s in transcript for s in ['♪', '♫']):
        lines = [l.strip() for l in re.split(r'[。！？\n]', transcript) if len(l.strip()) > 2]
        if len(lines) > 8:
            short_lines = sum(1 for l in lines if len(l) < 12)
            if short_lines > len(lines) * 0.5:
                score += 3
                reasons.append(f"大量短重复句 ({short_lines}/{len(lines)} 行 < 12字)")

    # 1c. Too short
    if len(transcript) < 30:
        score += 1
        reasons.append(f"字幕过短 ({len(transcript)}字)")

    # 1d. Garbled text (excessive punctuation ratio)
    punct_count = sum(1 for c in transcript if c in '，。！？、；：""''（）…—·')
    if len(transcript) > 100 and punct_count > len(transcript) * 0.25:
        score += 1
        reasons.append("标点占比异常高")

    # ── Layer 2: Title-transcript match ─────────────────────────────────

    overlap = title_transcript_overlap_score(title, transcript)

    # 2a. Title keywords barely appear in transcript
    title_kw = extract_keywords(title)
    title_kw = {w for w in title_kw if len(w) >= 2}
    meaningful_title = len(title_kw) >= 2 and len(title) >= 8

    if meaningful_title and overlap == 0 and len(transcript) > 300:
        score += 2
        reasons.append(f"标题关键词 ({', '.join(list(title_kw)[:3])}) 在字幕中几乎未出现")

    # 2b. Tech title but no tech keywords in transcript
    is_tech_title = any(kw in title.lower() for kw in
        ['git', 'github', '代码', '教程', '开源', '编程', '测试', '算法',
         '开发', 'vibe', 'coding', '项目', '技术', '程序员', '软件',
         '框架', '前端', '后端', '部署', '工程', '调试'])

    if is_tech_title and len(transcript) > 200:
        tech_kw = sum(transcript.lower().count(kw.lower()) for kw in _TECH_KEYWORDS)
        non_tech_kw = sum(transcript.lower().count(kw.lower()) for kw in _NON_TECH_KEYWORDS)

        if tech_kw == 0:
            score += 2
            reasons.append("技术类标题但字幕无任何技术词汇")
        elif non_tech_kw > tech_kw + 2 and non_tech_kw > 3:
            score += 2
            reasons.append(f"技术标题但字幕含大量非技术词 (非技术{non_tech_kw} vs 技术{tech_kw})")

    return (score >= 3, '; '.join(reasons) if reasons else f'通过 (score={score})', score)

def run_whisper_pipeline(audio_args, title, whisper_model, device,
                         whisper_language, whisper_model_dir, whisper_temp):
    bvid_input = audio_args[0]
    eprint(f'🎧 Downloading audio...')
    audio_out, audio_err, audio_code = run_script(FETCH_AUDIO_PY, *audio_args)

    # Parse JSON from audio script regardless of exit code
    err_json = {}
    if audio_out.strip():
        try:
            err_json = json.loads(audio_out)
        except json.JSONDecodeError:
            pass

    if audio_code != 0:
        return {
            "status": "failed",
            "phase": err_json.get("phase", "playurl"),
            "message": err_json.get("message") or err_json.get("detail") or audio_err or "音频下载失败",
            "detail": err_json.get("detail", "")
        }

    if not audio_out.strip():
        return {"status": "failed", "phase": "playurl",
                "message": audio_err or "音频下载脚本没有输出"}

    try:
        audio_info = json.loads(audio_out)
    except json.JSONDecodeError:
        return {"status": "failed", "phase": "playurl", "detail": audio_out[:300]}

    if audio_info.get('status') == 'error':
        return {
            "status": "failed",
            "phase": audio_info.get("phase", "playurl"),
            "message": audio_info.get("message") or audio_info.get("detail", "音频下载失败"),
            "detail": audio_info.get("detail", "")
        }

    audio_path = audio_info.get('audio_file', '')
    if not audio_path or not os.path.exists(audio_path):
        return {"status": "failed", "phase": "download",
                "detail": f"File not found: {audio_path}"}

    audio_mb = os.path.getsize(audio_path) / (1024 * 1024)
    est_sec = max(1, int(audio_mb * 3))
    eprint(f'🎙 Transcribing with Whisper ({whisper_model}, {device}) ~{est_sec}s...')

    wo_kwargs = ['--input', audio_path, '--model', whisper_model,
                 '--device', device, '--model-dir', str(whisper_model_dir)]
    if whisper_language:
        wo_kwargs.extend(['--language', whisper_language])

    wo, we, wc = run_script(WHISPER_PY, *wo_kwargs, timeout=1800)

    if wc != 0 or not wo.strip():
        return {"status": "failed", "phase": "whisper", "detail": we or wo,
                "message": "Whisper 转写失败。尝试 --device cpu 或换模型。"}

    try:
        wr = json.loads(wo)
    except json.JSONDecodeError:
        return {"status": "failed", "phase": "whisper", "detail": wo[:300]}

    if wr.get('status') == 'error':
        return {"status": "failed", "phase": "whisper", "detail": wr.get('detail', '')}

    transcript = wr.get('text', '')
    if not transcript:
        return {"status": "failed", "phase": "whisper", "detail": "空结果"}

    bvid_key = audio_info.get('bvid', bvid_input)
    audio_page = audio_info.get('page')
    if audio_page:
        bvid_key = f"{bvid_key}_p{audio_page}"
    txt_path, meta_path = save_output(
        bvid=bvid_key, title=title or audio_info.get('title', ''),
        transcript=transcript, source_type='whisper',
        metadata={'source': 'whisper', 'model': whisper_model, 'device': device,
                  'audio_file': audio_path})

    return {"status": "success", "source": "whisper",
            "title": title or audio_info.get('title', ''),
            "transcript_file": str(txt_path),
            "metadata_file": str(meta_path),
            "char_count": len(transcript),
            "message": "Whisper 转写已完成，请总结。"}


def main():
    if len(sys.argv) < 2:
        print(json.dumps({"error": "missing_args",
                          "message": "用法: python analyze_bilibili.py <BV号或URL> [--whisper] [--auto] [--force-whisper] [--whisper-model small] [--device cuda]"},
                         ensure_ascii=False))
        sys.exit(1)

    bvid_input = sys.argv[1]
    mode_whisper = '--whisper' in sys.argv
    mode_auto = '--auto' in sys.argv
    mode_force = '--force-whisper' in sys.argv
    verify_mode = '--verify-subtitle' in sys.argv
    whisper_model = os.environ.get('WHISPER_MODEL', 'small')
    device = os.environ.get('WHISPER_DEVICE', 'cuda')
    whisper_language = None
    show_timestamps = '--timestamps' in sys.argv
    language_chain = None
    page_num = None
    whisper_model_dir = Path(os.environ.get('WHISPER_MODEL_DIR', '~/.hermes/whisper/models'))
    whisper_temp = Path(os.environ.get('WHISPER_TEMP', '~/.hermes/whisper/temp'))

    os.makedirs(whisper_model_dir, exist_ok=True)
    os.makedirs(whisper_temp, exist_ok=True)

    for i, arg in enumerate(sys.argv):
        if arg == '--whisper-model' and i + 1 < len(sys.argv):
            whisper_model = sys.argv[i + 1]
        if arg == '--device' and i + 1 < len(sys.argv):
            device = sys.argv[i + 1]
        if arg == '--language' and i + 1 < len(sys.argv):
            language_chain = sys.argv[i + 1]
        if arg == '--whisper-language' and i + 1 < len(sys.argv):
            whisper_language = sys.argv[i + 1]
        if arg == '--page' and i + 1 < len(sys.argv):
            page_num = int(sys.argv[i + 1])

    sub_args = [str(FETCH_SUB_PY), bvid_input, '--json']
    if show_timestamps:
        sub_args.append('--timestamps')
    if language_chain:
        sub_args.extend(['--language', language_chain])
    if page_num:
        sub_args.extend(['--page', str(page_num)])

    # ── Phase 1: Subtitles ────────────────────────────────────────────────
    if not mode_force:
        eprint(f'📡 Checking subtitles for {bvid_input}...')
        sub_out, sub_err, sub_code = run_script(*sub_args)

        # Always try to parse JSON from stdout, regardless of exit code
        result = {}
        if sub_out.strip():
            try:
                result = json.loads(sub_out)
            except json.JSONDecodeError:
                pass

        # Error from fetch_subtitle.py (cookie, API, invalid page, etc.)
        if result.get("status") == "error" or result.get("error"):
            print(json.dumps({
                "status": "failed",
                "phase": result.get("phase", result.get("error", "subtitle")),
                "message": result.get("message", "字幕提取失败"),
                "detail": result.get("detail", "")
            }, ensure_ascii=False))
            sys.exit(1)

        # Script failed AND no usable JSON → unknown failure
        if sub_code != 0 and not result:
            print(json.dumps({
                "status": "failed", "phase": "subtitle",
                "message": "字幕提取脚本异常退出",
                "detail": sub_err[:500]
            }, ensure_ascii=False))
            sys.exit(1)

        # Multi-P → ask user to pick
        if result.get('is_multi_p'):
            print(json.dumps({
                "status": "needs_page_selection",
                "title": result.get("title", ""),
                "pages": result.get("pages", []),
                "message": "该视频有多个分P，请使用 --page N 参数指定要查看的集数"
            }, ensure_ascii=False))
            return

        if result.get('has_subtitles'):
            title = result.get('title', '')
            transcript = result.get('text', '')
            
            # --verify-subtitle: check subtitle credibility before accepting
            if verify_mode and transcript:
                suspicious, reason, _score = check_subtitle_credibility(title, transcript)
                if suspicious:
                    next_parts = [sys.executable, sys.argv[0], f'"{bvid_input}"', '--force-whisper']
                    if page_num:
                        next_parts.extend(['--page', str(page_num)])
                    if whisper_language:
                        next_parts.extend(['--whisper-language', whisper_language])
                    
                    if mode_auto:
                        audio_args = [bvid_input]
                        if page_num:
                            audio_args.extend(['--page', str(page_num)])
                        rw = run_whisper_pipeline(
                            audio_args, title, whisper_model, device,
                            whisper_language, whisper_model_dir, whisper_temp)
                        print(json.dumps(rw, ensure_ascii=False))
                        return
                    
                    print(json.dumps({
                        "status": "subtitle_suspicious",
                        "title": title, "reason": reason,
                        "message": "字幕可信度低，建议使用 --force-whisper 重新转写。",
                        "next_command": " ".join(next_parts)
                    }, ensure_ascii=False))
                    return
            
            if transcript:
                txt_path, meta_path = save_output(
                    bvid=result.get('bvid', bvid_input), title=title,
                    transcript=transcript, source_type='subtitle',
                    metadata={'source': 'subtitle',
                              'language': result.get('language', 'zh'),
                              'subtitles_count': result.get('subtitles_count', 0)})
                print(json.dumps({"status": "success", "source": "subtitle",
                                  "title": title,
                                  "transcript_file": str(txt_path),
                                  "metadata_file": str(meta_path),
                                  "char_count": len(transcript),
                                  "message": "字幕已提取，请总结。"},
                                 ensure_ascii=False))
                return

        # No subtitles — determine action
        title = result.get('title', '') if result else ''

        if mode_auto or mode_force:
            pass  # go to whisper
        elif mode_whisper:
            pass  # go to whisper
        else:
            # Build next_command preserving all flags
            next_parts = [sys.executable, sys.argv[0], f'"{bvid_input}"', '--whisper']
            if page_num:
                next_parts.extend(['--page', str(page_num)])
            if language_chain:
                next_parts.extend(['--language', language_chain])
            if whisper_language:
                next_parts.extend(['--whisper-language', whisper_language])
            next_command = ' '.join(next_parts)

            print(json.dumps({
                "status": "needs_confirmation",
                "reason": "no_subtitles",
                "title": title,
                "message": "该视频没有可用字幕。是否下载音频并使用 Whisper 转写？",
                "next_command": next_command
            }, ensure_ascii=False))
            return

    # ── Whisper pipeline ──────────────────────────────────────────────────
    if mode_force:
        sub_out, _, _ = run_script(*sub_args)
        try:
            r = json.loads(sub_out) if sub_out else {}
        except json.JSONDecodeError:
            r = {}
        title = r.get('title', '')

    audio_args = [bvid_input]
    if page_num:
        audio_args.extend(['--page', str(page_num)])

    result = run_whisper_pipeline(audio_args, title, whisper_model, device,
                                  whisper_language, whisper_model_dir, whisper_temp)
    print(json.dumps(result, ensure_ascii=False))
    if result['status'] != 'success':
        sys.exit(1)


if __name__ == '__main__':
    main()
