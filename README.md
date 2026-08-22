# Daily Sanatan Verse — automated Hindi devotional channel

A four-step pipeline that produces one devotional video per day and uploads it to
YouTube. The verse is generated per run by the Claude API — there is no source
corpus to maintain.

```
generate_verse.py  →  synthesize_audio.py  →  render_video.py  →  upload_youtube.py
   verse.json           narration.mp3            <date>.mp4          YouTube video id
```

`run_daily_pipeline.py` runs all four. Each step is also runnable on its own so a
failure can be inspected and retried without redoing the whole chain.

---

## 1. Prerequisites

Two things on this machine are not ready yet:

**Python 3.10 or newer.** The system Python here is 3.9.6, and the `anthropic` 1.x SDK
requires 3.10+. On 3.9 `pip` silently resolves an old 0.x release whose API differs from
what this code calls.

```bash
brew install python@3.12
```

**ffmpeg**, for rendering and for reading audio durations:

```bash
brew install ffmpeg
```

Then set up the project:

```bash
cd ~/Desktop/devotional-channel-hindu
/opt/homebrew/bin/python3.12 -m venv .venv
./.venv/bin/pip install -r requirements.txt
cp .env.example .env
```

---

## 2. API keys

### Anthropic

Create a key at <https://console.anthropic.com/settings/keys> and put it in `.env` as
`ANTHROPIC_API_KEY`.

Cost is roughly **$0.05–0.15 per video** at the configured `claude-opus-5` / `effort:
high` settings — call it $2–5 a month for a daily upload. Dropping `generation.effort`
to `medium` in `config.json` cuts that meaningfully; it is the first dial to turn if the
bill matters more than the prose.

### YouTube

1. In the [Google Cloud console](https://console.cloud.google.com/), create a project
   and enable the **YouTube Data API v3**.
2. Configure the OAuth consent screen (External is fine) and add your own Google account
   as a test user.
3. Create an **OAuth client ID** of type **Desktop app**, download the JSON, and save it
   as `client_secret.json` in this directory.
4. Run the auth flow once, by hand, so a browser can open:

```bash
./.venv/bin/python -c "from src.config import load_dotenv; load_dotenv(); from src.upload_youtube import get_credentials; get_credentials(); print('authorised')"
```

That writes `token.json`, which every later run refreshes silently. **Do this before
scheduling anything** — cron cannot open a browser.

> The default API quota is 10,000 units/day and an upload costs ~1,600, so roughly six
> uploads a day. A daily schedule sits well inside that.

---

## 3. Background art

Drop a few vertical images (1080×1920 or larger) into `assets/backgrounds/`. One is
picked at random per run, scaled to cover, and given a slow zoom. Temple photography,
paintings, and abstract gradients all work; anything with text or faces in the lower
third will fight the captions.

If the folder is empty the pipeline still runs and falls back to a solid indigo frame —
useful for a first test, not for publishing.

**Use images you have the rights to.** A copyright strike on a new channel is expensive
to undo.

---

## 4. First run

Render without publishing, then watch the file:

```bash
./.venv/bin/python run_daily_pipeline.py --skip-upload
open output/$(date +%F)/$(date +%F).mp4
```

Check three things specifically:

- **Pronunciation.** The TTS voice reads Devanagari well but is not a Sanskrit reciter.
  Conjuncts and long vowels in the shloka are where it slips.
- **Caption timing and wrapping.** Captions are timed per narration section, so they
  should change exactly when the narrator moves on.
- **The verse reference.** Confirm the chapter and verse actually match the quoted text.
  This is the failure that costs you credibility with this audience, and it is the one
  you cannot automate away.

If the audio is right but you want a different look, re-render without paying for
generation again:

```bash
./.venv/bin/python run_daily_pipeline.py --skip-upload --reuse
```

Then do a real upload — it stays private:

```bash
./.venv/bin/python run_daily_pipeline.py
```

---

## 5. Going public

`config.json` ships with `youtube.privacy_status: "private"`. Run it that way for about
a week and watch each video end to end before changing it. Mispronounced mantras and
wrong verse citations get called out fast in this niche, and the review step is worth
more here than the automation is.

When you are ready, either edit `config.json` or pass `--privacy public`.

---

## 6. Scheduling

### cron

```bash
crontab -e
```

```cron
30 1 * * * cd /Users/ankur/Desktop/devotional-channel-hindu && ./.venv/bin/python run_daily_pipeline.py >> output/cron.log 2>&1
```

Use the absolute venv python — cron's `PATH` will not find `ffmpeg` in
`/opt/homebrew/bin` either, so if rendering fails only under cron, add
`PATH=/opt/homebrew/bin:/usr/bin:/bin` at the top of the crontab.

On macOS, cron needs Full Disk Access (System Settings → Privacy & Security) to read
files under `~/Desktop`. `launchd` is the better-supported option if you hit that wall.

### n8n

`n8n_workflow.json` is the same schedule as a workflow: import it, and it runs the
pipeline daily at 01:30 and branches on the exit code. Point the **Run pipeline** node's
command at this directory if you move it, and attach a notification node (Slack, email,
Telegram) to **Failed — inspect log** so silent breakage surfaces.

---

## Configuration

Everything tunable lives in `config.json`.

| Key | What it does |
| --- | --- |
| `channel.topic_pool` | Scriptures drawn from at random each run |
| `generation.model` | `claude-opus-5`; the model that writes the verse package |
| `generation.effort` | `low`/`medium`/`high`/`xhigh`/`max` — quality vs. cost |
| `generation.history_lookback` | How many past verses are sent as "don't repeat these" |
| `tts.provider` | `edge` (free, no credentials) or `google` (Cloud TTS, needs a key) |
| `tts.voice` | edge-tts voice; `hi-IN-SwaraNeural` is the female alternative |
| `video.width` / `height` | `1080×1920` for Shorts; `1920×1080` for standard |
| `video.font_name` | Any installed Devanagari font |
| `video.max_duration_seconds` | Length target the generation prompt is held to |
| `youtube.privacy_status` | `private` until you have reviewed a week of output |

To switch TTS to Google Cloud, set `tts.provider` to `"google"`, uncomment
`google-cloud-texttospeech` in `requirements.txt`, and point
`GOOGLE_APPLICATION_CREDENTIALS` at a service-account key.

## Layout

```
config.json              all tunable settings
.env                     secrets (gitignored)
run_daily_pipeline.py    orchestrator
n8n_workflow.json        importable n8n schedule
src/generate_verse.py    Claude API → verse.json
src/synthesize_audio.py  verse.json → narration.mp3 + per-section timings
src/render_video.py      background + captions + audio → mp4
src/upload_youtube.py    resumable upload via YouTube Data API v3
src/history.py           published-verse log, used for de-duplication
assets/backgrounds/      your background images
output/<date>/           per-run working directory and final mp4
state/history.json       what has been published
```

## Repeats

`state/history.json` records every published verse. The last
`generation.history_lookback` sources are passed to the model as an exclusion list, so
repeats only start becoming likely once you have exhausted a scripture's well-known
verses. Widen `channel.topic_pool` before that happens.
