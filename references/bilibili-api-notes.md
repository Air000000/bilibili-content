# Bilibili API Notes

## Endpoints Used

| Endpoint | Purpose | Auth |
|----------|---------|------|
| `x/web-interface/view?bvid=` | Get video info (title, CID, pages) | None (public) |
| `x/player/v2?bvid=&cid=` | Get subtitle list | Cookie |
| `x/player/playurl?bvid=&cid=` | Get audio/video stream URLs | Cookie |

## Cookie Requirements

| Cookie | Required | Notes |
|--------|----------|-------|
| `SESSDATA` | Yes | Login session |
| `bili_jct` | Yes | CSRF token |
| `DedeUserID` | Yes | User ID |

## Known Issues

- **Subtitle/audio mismatch**: For variety clips and compilation videos, the audio stream may not match the subtitle track. This is a Bilibili CDN issue. Retry with a different video if this happens.
- **412 Precondition Failed**: Bilibili's anti-scraping system. Usually resolved by refreshing cookies.
- **Cookie expiry**: Cookies last several months but will eventually expire. Refresh via DevTools.
