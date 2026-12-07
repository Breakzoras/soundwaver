"""Τα τεστ των διορθώσεων μετά τον δεύτερο έλεγχο."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import app

fails = []


def check(name, got, want):
    if got != want:
        fails.append(f'{name}: got {got!r}, want {want!r}')
        print(f'  X   {name}: got {got!r}')
    else:
        print(f'  ok  {name}')


print('--- κοστος: παντα 4 δεκαδικα ---')
check('15s mini', app.calculate_cost(15, 'openai', 'gpt-4o-mini-transcribe')['display'], '$0.0008')
check('30s gpt-transcribe', app.calculate_cost(30, 'openai', 'gpt-transcribe')['display'], '$0.0022')
check('90s mini', app.calculate_cost(90, 'openai', 'gpt-4o-mini-transcribe')['display'], '$0.0045')
check('600s mini', app.calculate_cost(600, 'openai', 'gpt-4o-mini-transcribe')['display'], '$0.0300')
check('3600s gpt-transcribe', app.calculate_cost(3600, 'openai', 'gpt-transcribe')['display'], '$0.2700')
check('1s δεν γινεται $0.0', app.calculate_cost(1, 'openai', 'gpt-4o-mini-transcribe')['display'], '$0.0001')
check('el keyterms 4 δεκ.', app.calculate_cost(1800, 'elevenlabs', keyterms=True)['display'],
      '2,880 credits (+$0.0250 λεξικό)')


class W:
    def __init__(self, text, conf):
        self.text = text
        self.confidence = conf
        self.start = 0.0


print('--- σημανση vs αφαιρεση fillers ---')
# timestamps ON: έτσι το έχει ρυθμισμένο ο Lu, και μόνο έτσι δουλεύει το
# clean_transcript (θέλει [MM:SS] μπροστά για να καθαρίσει μια γραμμή).
cfg_both = {'mark_low_confidence': True, 'confidence_threshold': 0.9,
            'filler_removal': True, 'timestamps_enabled': True,
            'diarization_enabled': False, 'timestamp_format': 'mm:ss'}
cfg_mark_only = dict(cfg_both, filler_removal=False)


class R:
    language_code = 'el'

    def __init__(self, words):
        self.words = words
        self.text = ' '.join(w.text for w in words)


info = {'filename': 'x.mp3', 'duration_formatted': '00:10', 'size_mb': 1}

# «Ναι.» με χαμηλη εμπιστοσυνη: με filler removal ON δεν σημαινεται, αρα σβηνεται
out = app.build_transcript_text(R([W('Ναι.', 0.2)]), cfg_both, info)
body = [l for l in out.split('\n') if l and not l.startswith('=') and ':' not in l]
check('filler line ΔΕΝ σημαινεται οταν θα σβηστει', '**' in out, False)
check('filler line οντως σβηνεται', 'Ναι.' in app.clean_transcript(out), False)

# Με filler removal OFF: σημαινεται κανονικα
out2 = app.build_transcript_text(R([W('Ναι.', 0.2)]), cfg_mark_only, info)
check('filler line σημαινεται οταν δεν σβηνεται', '**Ναι.**' in out2, True)

# Κανονικη λεξη με χαμηλη εμπιστοσυνη: σημαινεται και στις δυο περιπτωσεις
out3 = app.build_transcript_text(R([W('Webdock.', 0.2)]), cfg_both, info)
check('κανονικη λεξη σημαινεται', '**Webdock.**' in out3, True)

# Υψηλη εμπιστοσυνη: καμια σημανση
out4 = app.build_transcript_text(R([W('Webdock.', 0.99)]), cfg_both, info)
check('υψηλη εμπιστοσυνη ΔΕΝ σημαινεται', '**' in out4, False)

# Ο ελεγχος τελους προτασης δεν χαλαει απο τα αστερακια
out5 = app.build_transcript_text(
    R([W('Ενα', 0.2), W('δυο.', 0.2), W('Τρια', 0.99)]), cfg_mark_only, info)
lines = [l for l in out5.split('\n') if '**' in l or 'Τρια' in l]
check('σπασιμο προτασης δουλευει με σημανση', len(lines), 2)

print('--- _chunks βγηκε ---')
import inspect
src = inspect.getsource(app.transcribe_openai)
check('κανενα _chunks', '_chunks' in src, False)
check('_model μενει', "'_model': model" in src, True)

print()
if fails:
    print(f'FAILED {len(fails)}')
    for f in fails:
        print('  ' + f)
    raise SystemExit(1)
print('ALL PASSED')
