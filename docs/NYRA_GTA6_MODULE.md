# NYRA — GTA 6 Content Rewards Module

NYRA records GTA 6 streamer clips, makes YouTube Shorts and thumbnails, and
prepares them for Content Rewards campaigns. **Manjot logs in, uploads, joins
campaigns, accepts terms and submits themselves** — NYRA only makes files.

## Channel
- YouTube: Cyber Singh GTA 6
- Content Rewards username: manjots5f
- Niche: GTA 6 streamer clips → YouTube Shorts + TikTok, paid per 1K views

## Folders
- All recordings, Shorts, thumbnails: `C:\Users\hp\OneDrive\Desktop\GTA 6\`
- Naming: `[STREAMER] [CONTENT] SHORT.mp4` / `[STREAMER] [CONTENT] THUMBNAIL.jpg`
- Font for drawtext: `C:\Windows\Fonts\arialbd.ttf`

## Campaigns (snapshot Nov 2026 — re-check every session)
Check URL: `https://contentrewards.com/c/campaigns/{ID}`

| Campaign | ID | CPM | Budget | Status |
|---|---|---|---|---|
| LACY GTA VI Marathon | a5c63fad-cd53-4b81-9305-4a2d1696872a | Pool | $12,500 | Open, joined |
| SypherPK | f2c529a0-6777-4e8a-b50b-4c8bd4e4d90f | $2/1K | $7,500 | Open, joined |
| ClipUp Logo | 802cf95a-ea84-4070-9a96-8a917831cb16 | varies | open | Open (add logo) |
| Lauren Hamden | dd617572-f0f7-4754-8df5-4c0deb81763a | $1.50/1K | $5,000 | Not joined |
| Dasgasd3m x RUCKUS | 051002dd-5c46-43d0-a446-43f2957ba3a9 | $2/1K | $1,000 | Clip limit |
| Bobby Van Riper | f583b069-ced7-49e5-9ed3-2d3a13d6df0c | varies | — | Clip limit |
| Lucky Latvian (Klipzy) | 168599e4-92fa-4e52-9ef6-2556a30381e7 | $2/1K | — | Clip limit |
| BICHOU Miami GTA 6 | f0b0fbac-c754-45e5-96f6-aef8796dac91 | varies | — | Clip limit |

## Streamers
LACY (twitch.tv/lacy), SypherPK (twitch.tv/sypherpk),
Lucky Latvian (twitch.tv/luckylatvian), Bichouu (twitch.tv/bichouu).

## Stream recording (with audio)
```bash
url=$(python -m yt_dlp --no-warnings -g -f best https://www.twitch.tv/STREAMER | head -1)
ffmpeg -hide_banner -loglevel error -y -i "$url" -t 180 -c copy -bsf:a aac_adtstoasc "OUTPUT.mp4"
```
Multiple takes: 3 × 180s with 480s gaps to catch different moments.
NYRA voice command: "NYRA lacy di stream record kar" (app/video/stream_recorder.py).

## Finding the best moment
- Contact sheet: `ffmpeg -y -i IN.mp4 -vf "fps=1/10,scale=480:-1,tile=4x5" -frames:v 1 -update 1 sheet.jpg`
- Loudness peaks (5s windows): astats RMS_level, sort, top 6.
- LACY layout 1920x1080@60: webcam top-left, chat top-right, marathon timer
  bottom-right, subtitles bottom-center. Gameplay crop: `crop=720:1080:600:0`.

## Short recipe (1080x1920)
- Top black band 1080x300: yellow hook line 1 (y=30, size 56), yellow line 2
  (y=100, size 56), white subtext (y=215, size 36).
- Bottom: gameplay `fps=30,crop=720:1080:600:0,scale=1080:1620`, vstack.
- Audio `loudnorm`; libx264 crf 20 medium; aac 192k.
- No emoji in drawtext; max ~25 chars per line at size 56.

## Thumbnail recipe (1280x720)
- One frame, `scale=1280:720`, yellow text size 72–96, `borderw=8` black, `y=h-160`.
- Crop out Twitch chat (e.g. `crop=1440:810:200:270`), `eq=brightness=0.06:contrast=1.15` for dark scenes.
- Never crude/explicit frames.

## Hooks that work
- `[STREAMER] [ACTION] IN GTA 6`
- `[SITUATION] IS INSANE / UNREAL / BROKEN`
- `GTA 6 [LOCATION/ACTIVITY] IS TOO REAL`
- `[CHARACTER] AFTER [X] HOURS NO SLEEP`
- `GTA 6 [STREAMER] PASSES OUT LIVE`

YouTube title: `GTA 6 [Hook] [Emoji] [Hours] #StreamerName #GTA6 #shorts`

## Submission rules
- Submit within 30 minutes of posting; public link only.
- One post = one campaign (never submit the same post twice).
- Submit immediately, don't wait for views. Campaign page → "Submit clip".

## YouTube upload settings
Made for kids: No · Visibility: Public · custom thumbnail.
Description: one-line clip description, "Subscribe: Cyber Singh GTA 6",
`#GTA6 #[Streamer] #GTA6Clips #GrandTheftAuto6 #GTAShorts #GamingShorts`.

## Done so far (Nov 21, 2026)
LACY GTA6 SHORT (youtube.com/shorts/NtSP9zvD0kQ), LACY GYM SHORT (LO5dUf4aivE),
LACY MORNING SHORT (OJqE9WMxEAo), LACY FIGHT GYM SHORT (zfVyjyt2AYM),
BICHOU GTA6 SHORT (uploaded, campaign limit reached), LACY SLEEP SHORT (upload pending).

## Workflow
1. Check campaigns (open / limit reached) 2. Check streamer is live
3. Fetch stream URL 4. Record 180s 5. Contact sheet 6. Loudness peaks
7. Pick best 60s 8. Make Short 9. Make thumbnail 10. Hand files to Manjot
11. Manjot uploads to YouTube 12. Manjot submits on Content Rewards within 30 min.

## Constraints
No fake/bought views · ask Manjot before joining any campaign · terms are
Manjot's to accept · keep email private · use they/them for Manjot.
