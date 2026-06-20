# Bilibili API Quirks & Known Issues

## Non-Deterministic Subtitle API

**Critical finding**: Bilibili's `x/player/v2` subtitle endpoint returns **different content on each call**. Tested 3 consecutive requests to the same video returned 718, 2240, and 626 chars with completely different text — none matching the video's actual content.

This means:
- Subtitle content is NOT stable — you cannot cache it or expect consistency
- `--verify-subtitle` only catches the current snapshot; a re-request may pass verification
- `--force-whisper` is the only reliable path for important content
- The subtitle API returns the content it happens to have cached for that CDN node at that moment

## Subtitle URL Malformation

The subtitle URL from the API sometimes returns just `https:` (protocol only, no host). This triggers `InvalidURL: No host supplied` in requests. The fix is to validate the URL before requesting:

```python
sub_url = selected.get('subtitle_url', '')
if not sub_url:
    return {'has_subtitles': False, 'error': 'empty_subtitle_url'}
if sub_url.startswith('//'):
    sub_url = 'https:' + sub_url
elif not sub_url.startswith('http'):
    return {'has_subtitles': False, 'error': f'invalid_subtitle_url: {sub_url}'}
```

## WBI Authentication

For playurl and other protected endpoints, Bilibili requires WBI signing:
1. Fetch `img_key` and `sub_key` from `x/web-interface/nav` response
2. Mix: `sorted([img_key, sub_key])` joined as string
3. Build params + `wts` (unix timestamp) → URL-encode → append mix_key → MD5 → `w_rid`

The old `player/v2` endpoint works with just cookies for subtitle data. The `player/wbi/v2` endpoint requires WBI signing. For actual audio/video stream URLs, use `x/player/playurl` with cookies (no WBI needed, currently working).

## Cookie Requirements

| Cookie | Use | Notes |
|--------|-----|-------|
| `SESSDATA` | Auth | URL-decoded form (`,` not `%2C`, `*` not `%2A`) |
| `bili_jct` | CSRF | Required for API calls |
| `DedeUserID` | User ID | Numeric |

Store URL-decoded in `.env`. The browser DevTools shows URL-encoded values — decode them first.

## 412 Precondition Failed

This is Bilibili's anti-scraping response. Common triggers:
- Missing or expired cookies
- Missing `Referer` header (must be `https://www.bilibili.com/video/{bvid}`)
- Too many requests in short period
- WBI signature missing or wrong

## Known API Limitations

| Limitation | Detail |
|------------|--------|
| Video info API | Returns basic metadata without auth (title, duration, CID) |
| Subtitle API | Non-deterministic; requires cookies; content may not match video |
| Playurl API | Returns audio/video streams; requires cookies; may 412 without proper headers |
| Download must be with cookies | Audio stream download requires `cookies=cookies` and video-specific `Referer` |
| No subtitles ≠ no content | ~10% of videos lack AI subtitles (news clips, live replays). Use Whisper fallback. |
| Multi-P needs --page | Without `--page`, multi-P videos return `needs_page_selection` |
