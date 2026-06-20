# Bilibili Subtitle URL Issues

## Symptom: `Invalid URL 'https:'`

When fetching subtitles, the script crashes with:
```
requests.exceptions.InvalidURL: Invalid URL 'https:': No host supplied
```

### Root Cause

Bilibili's subtitle API (`x/player/v2`) sometimes returns a `subtitle_url` field that is empty, malformed, or only contains a protocol prefix. The old code blindly prepended `'https:'` to any URL not starting with `http`, producing `'https:'` when the source was empty.

### Fix Applied

In `fetch_subtitle.py`, the `get_subtitle()` function now validates the URL before making the request:

```python
sub_url = selected.get('subtitle_url', '')
if not sub_url:
    return {'has_subtitles': False, 'error': 'empty_subtitle_url'}
if sub_url.startswith('//'):
    sub_url = 'https:' + sub_url
elif sub_url.startswith('/'):
    sub_url = 'https://aisubtitle.hdslb.com' + sub_url
elif not sub_url.startswith('http'):
    sub_url = 'https://aisubtitle.hdslb.com/' + sub_url
```

This handles:
- Empty URL → early return with error
- Protocol-relative URL (`//host/path`) → add `https:`
- Absolute path (`/bfs/...`) → add default host
- Relative path without scheme → add default host + slash
- Normal URL → pass through

### Retry Behavior

Bilibili's subtitle CDN (`aisubtitle.hdslb.com`) is known to be intermittently unavailable. If a subtitle fetch fails, retrying the same request 5-10 seconds later often succeeds. The current implementation does NOT auto-retry — consider adding a retry decorator if flakiness becomes a problem.
