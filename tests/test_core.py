"""Focused tests για τις νέες συναρτήσεις του Soundwaver (2026-09-03)."""
import sys
import math
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app

fails = []


def check(name, got, want):
    if got != want:
        fails.append(f'{name}: got {got!r}, want {want!r}')
    else:
        print(f'  ok  {name}')


print('--- normalize_keyterms ---')
check('list basic', app.normalize_keyterms(['OpenClaw', 'Ερμής']), ['OpenClaw', 'Ερμής'])
check('string newlines', app.normalize_keyterms('OpenClaw\nΕρμής'), ['OpenClaw', 'Ερμής'])
check('string commas', app.normalize_keyterms('OpenClaw, Ερμής'), ['OpenClaw', 'Ερμής'])
check('dedup', app.normalize_keyterms(['a', 'a', 'b']), ['a', 'b'])
check('drop >5 words', app.normalize_keyterms(['one two three four five six']), [])
check('keep 5 words', app.normalize_keyterms(['one two three four five']), ['one two three four five'])
check('drop >=50 chars', app.normalize_keyterms(['x' * 50]), [])
check('keep 49 chars', app.normalize_keyterms(['x' * 49]), ['x' * 49])
check('cap at 100', len(app.normalize_keyterms([f'w{i}' for i in range(150)])), 100)
check('empty', app.normalize_keyterms([]), [])
check('none-ish', app.normalize_keyterms(None), [])

print('--- pick_openai_model ---')
check('auto + diarize', app.pick_openai_model({'openai_model': 'auto', 'diarization_enabled': True}),
      'gpt-4o-transcribe-diarize')
check('auto no diarize', app.pick_openai_model({'openai_model': 'auto', 'diarization_enabled': False}),
      'gpt-transcribe')
check('manual wins', app.pick_openai_model({'openai_model': 'whisper-1', 'diarization_enabled': True}),
      'whisper-1')
check('missing key defaults auto', app.pick_openai_model({'diarization_enabled': True}),
      'gpt-4o-transcribe-diarize')

print('--- detect_speakers ---')
t1 = '[00:05] A: Γεια σου\n[00:09] B: Γεια\n[00:12] A: Τι κανεις'
check('with timestamps', app.detect_speakers(t1), ['A', 'B'])
t2 = 'A: ena\nB: dyo\nC: tria'
check('no timestamps', app.detect_speakers(t2), ['A', 'B', 'C'])
t3 = '[00:05] Καθαρο κειμενο χωρις ομιλητες'
check('none', app.detect_speakers(t3), [])
t4 = '[01:02:03] A: με ωρες'
check('hh:mm:ss', app.detect_speakers(t4), ['A'])
check('header not a speaker', app.detect_speakers('SOUNDWAVER TRANSCRIPT\nΑρχείο: x.mp3'), [])

print('--- rename_speakers ---')
check('rename both', app.rename_speakers(t1, {'A': 'Λούης', 'B': 'Μαρία'}),
      '[00:05] Λούης: Γεια σου\n[00:09] Μαρία: Γεια\n[00:12] Λούης: Τι κανεις')
check('partial', app.rename_speakers(t2, {'A': 'Λου'}), 'Λου: ena\nB: dyo\nC: tria')
check('empty name skipped', app.rename_speakers(t2, {'A': '   '}), t2)
check('no mapping', app.rename_speakers(t2, {}), t2)

print('--- calculate_cost ---')
c = app.calculate_cost(600, 'openai', 'gpt-4o-mini-transcribe')
check('mini 10min', c['display'], '$0.0300')
c = app.calculate_cost(600, 'openai', 'gpt-transcribe')
check('gpt-transcribe 10min', c['display'], '$0.0450')
c = app.calculate_cost(600, 'openai', 'whisper-1')
check('whisper 10min', c['display'], '$0.0600')
c = app.calculate_cost(600, 'openai', 'unknown-model')
check('unknown falls back', c['display'], '$0.0600')
c = app.calculate_cost(1800, 'elevenlabs')
check('el 30min credits', c['display'], '2,880 credits')
c = app.calculate_cost(1800, 'elevenlabs', keyterms=True)
check('el keyterms extra', c['display'], '2,880 credits (+$0.0250 λεξικό)')

print('--- chunk sizing math ---')
bps = app.CHUNK_BITRATE_KBPS * 1000 / 8
max_sec = (app.WHISPER_MAX_SIZE * 0.9) / bps
print(f'  max chunk = {max_sec/60:.1f} min at {app.CHUNK_BITRATE_KBPS}k')
check('chunk under 25MB', max_sec * bps <= app.WHISPER_MAX_SIZE, True)
# 60λεπτο αρχείο: παλιά λογική σε 100MB input -> 5 κομματια. Νεα -> 3.
dur_60min = 3600
check('60min -> 3 chunks', max(1, math.ceil(dur_60min / max_sec)), 3)
check('20min -> 1 chunk', max(1, math.ceil(1200 / max_sec)), 1)

print()
if fails:
    print(f'ΑΠΕΤΥΧΑΝ {len(fails)}:')
    for f in fails:
        print('  X ' + f)
    sys.exit(1)
print('ΟΛΑ ΠΕΡΑΣΑΝ')
