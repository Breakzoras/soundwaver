# Soundwaver

A small local web app that turns audio and video files into plain text transcripts.
You drop files in the browser, pick ElevenLabs Scribe v2 or OpenAI, and get a `.txt`
with timestamps and speaker labels (A, B, C) in a folder you choose.

I built it for myself. I wanted my meetings and calls on paper without taking notes,
I wanted the text out of videos and podcasts for articles, and the ready-made
transcription apps were monthly subscriptions. Here you bring your own API key and
pay the provider only for the minutes you actually send.

Made by [Luram AI Agency](https://luram.gr) in Thessaloniki, Greece. MIT licence.
The interface is in Greek.

![Start screen](docs/screenshots/1-home.png)

## What it does

- **Two engines.** ElevenLabs Scribe v2 (word timestamps, up to 32 speakers, files up
  to 2 GB in one go) or OpenAI (`gpt-4o-transcribe-diarize`, `gpt-transcribe`,
  `gpt-4o-mini-transcribe`, `whisper-1`). On `auto` it picks the diarize model when you
  want speakers and the cheaper one when you do not.
- **Audio and video.** MP3, WAV, M4A, FLAC, OGG, AAC and the rest for audio. MP4, MKV,
  AVI, MOV, WEBM, FLV and WMV for video: FFmpeg pulls the audio out first.
- **Long files.** OpenAI takes 25 MB per request, so long recordings are cut into
  pieces of about 24 minutes and stitched back together. Big WAV and FLAC files are
  compressed to MP3 before upload.
- **Many files at once**, written as one combined transcript or one file each.
- **Cost before you press the button**, per file and in total.
- **Cleanup.** Optional removal of filler words (um, uh, hmm and their Greek
  cousins), optional real names for speakers A, B and C, optional marking of words the engine was
  unsure about.
- **A term list** of names and brands, so the engine spells them your way.
- **Extra formats** from ElevenLabs at no extra charge: srt, docx, pdf, html.

![A file added, ready to transcribe](docs/screenshots/2-file-and-options.png)

## Install

You need Windows, Python (tested on 3.14), and [FFmpeg](https://ffmpeg.org/) on your PATH.
The app opens finished transcripts in Notepad, which is why it is Windows only for now.

```bash
git clone https://github.com/Breakzoras/soundwaver.git
cd soundwaver
python -m venv venv
venv\Scripts\pip install -r requirements.txt
venv\Scripts\python app.py
```

It opens `http://localhost:4300` in your browser. Open Settings (the cog, top right),
paste your ElevenLabs and/or OpenAI key, press Test, then Save. `start.bat` does the
last step with a double click.

Your keys stay in `config.json` next to `app.py`. That file is in `.gitignore`; never
commit it. `config.example.json` shows the shape.

![Settings](docs/screenshots/3-settings.png)

## Costs

You pay the provider directly, by the minute. Check their pricing pages before a big
batch, prices change. The app shows its own estimate before every run.

## Honest status

Beta, used daily by one person. ElevenLabs and OpenAI both worked end to end in
February 2026. A refresh in September 2026 added the OpenAI model picker, the
`diarized_json` speaker parsing, server side chunking and the extra output files.
Those four were written against the official SDKs and have not yet been run against
the live APIs. If one breaks for you, please open an issue.

Speaker letters are not guaranteed to match across pieces of a long file on OpenAI,
since each piece is transcribed on its own. ElevenLabs takes the whole file and does
not have this problem.

## Tests

```bash
venv\Scripts\python tests\test_core.py
venv\Scripts\python tests\test_marking_and_cost.py
```

## License

MIT, see [LICENSE](LICENSE). FFmpeg, the ElevenLabs SDK and the OpenAI SDK carry
their own licences.
