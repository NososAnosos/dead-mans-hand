# Voice studio

A local page for auditioning the room's voices and keeping the takes.

```sh
python3 tools/voice_studio/app.py --open      # http://127.0.0.1:8791
```

No Python packages. It needs `edge-tts` for the neural voices (network) and
`ffmpeg` to convert them to WAV; `espeak-ng` gives an offline fallback for
timing a read.

## What it does

- **Six cards**, one per house player, each with its portrait, style, assigned
  voice, rate and pitch. The assignment lives in `voices.json`, next to the app.
- **Speak** any line in that voice. **Speak + save** keeps the take. **alt line**
  swaps in the character's other stock line.
- **Voice picker** per card lists the engine's English voices (26 on edge-tts),
  so casting a different voice is one click and persists to `voices.json`.
- **slower / faster** nudges the rate by 4% at a time and saves it.
- **Saved clips** sit under each card with a player and a delete button. They
  live in `data/voice-clips/<persona>/<the-line>.wav` (gitignored): one file per
  line, so re-speaking the same words replaces the take instead of piling up.

## Current casting

| Player | Voice | Rate / pitch | Why |
|---|---|---|---|
| Baron | `en-GB-RyanNeural` | -6% / -4Hz | calm control, unhurried |
| Hex | `en-US-GuyNeural` | +14% / +6Hz | pressure, a little too loud |
| Marrow | `en-US-SteffanNeural` | -8% / -3Hz | flat, low, few words |
| Reaper | `en-GB-ThomasNeural` | -14% / -6Hz | quiet and slow, the trap |
| Vesper | `en-GB-SoniaNeural` | +4% / +2Hz | sly, conversational |
| Widow | `en-US-AriaNeural` | -4% / +0Hz | even-tempered, precise |

Change any of them in the page and it writes back to `voices.json`.

## Notes

- edge-tts needs a sign on rate and pitch (`+0Hz`, not `0Hz`); the app
  normalises that for you.
- The engine shell-out is serialised, so pressing six buttons at once queues
  them instead of hammering the endpoint.
- Clips are WAV, mono, 24 kHz. Hand them straight to the video editor.
- Nothing here touches the room or the chain: it is a casting aid, not part of
  the product path.
