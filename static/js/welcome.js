/* Soundwaver: first-run welcome.
   Opens by itself when no key is saved yet. The member picks a service, pastes a key,
   and it is tested before it counts. The key is written only to config.json on this computer. */
(function () {
    'use strict';
    const $ = (s) => document.querySelector(s);
    const modal = $('#modal-welcome');
    if (!modal) return;

    const SERVICES = {
        elevenlabs: { field: 'api_key', test: '/api/test-key', placeholder: 'Επικόλλησε το κλειδί του ElevenLabs...' },
        openai: { field: 'openai_api_key', test: '/api/test-openai-key', placeholder: 'Επικόλλησε το κλειδί του OpenAI...' }
    };
    let service = 'elevenlabs';
    const input = $('#welcome-key');
    const status = $('#welcome-status');
    const saveBtn = $('#welcome-save');
    const keepBtn = $('#welcome-keep');

    function pick(name) {
        service = name;
        document.querySelectorAll('.welcome-choice').forEach(function (el) {
            const on = el.dataset.service === name;
            el.classList.toggle('selected', on);
            el.setAttribute('aria-checked', on ? 'true' : 'false');
        });
        document.querySelectorAll('.welcome-getkey').forEach(function (el) {
            el.hidden = el.dataset.service !== name;
        });
        input.placeholder = SERVICES[name].placeholder;
        setStatus('', '');
        keepBtn.hidden = true;
    }

    // Turn the service's technical reply into one plain sentence.
    function explain(err) {
        if (/401|invalid|incorrect|unauthori[sz]ed|authentication/i.test(err)) {
            return 'Η υπηρεσία δεν δέχτηκε το κλειδί. Έλεγξε ότι το αντέγραψες ολόκληρο, χωρίς κενά.';
        }
        if (/quota|billing|402|429|credit/i.test(err)) {
            return 'Το κλειδί είναι σωστό, αλλά ο λογαριασμός σου στην υπηρεσία δεν έχει υπόλοιπο ή όριο.';
        }
        if (/connect|timeout|timed out|network|resolve|ssl/i.test(err)) {
            return 'Δεν βρέθηκε σύνδεση με την υπηρεσία. Έλεγξε το ίντερνετ και ξαναδοκίμασε.';
        }
        return 'Η δοκιμή δεν πέρασε. Μήνυμα της υπηρεσίας: ' + err.slice(0, 160);
    }

    function setStatus(text, kind) {
        status.textContent = text;
        status.className = 'settings-hint' + (kind ? ' ' + kind : '');
    }

    async function saveKey(value) {
        const body = { transcription_engine: service };
        body[SERVICES[service].field] = value;
        const res = await fetch('/api/config', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(body)
        });
        if (!res.ok) throw new Error('HTTP ' + res.status);
    }

    function finish() {
        modal.style.display = 'none';
        if (typeof loadConfig === 'function') loadConfig();
    }

    async function testAndSave() {
        const key = input.value.trim();
        if (!key) { setStatus('Επικόλλησε πρώτα το κλειδί σου.', 'error'); input.focus(); return; }
        saveBtn.disabled = true;
        keepBtn.hidden = true;
        setStatus('Δοκιμή του κλειδιού...', '');
        try {
            await saveKey(key);
            const res = await fetch(SERVICES[service].test, { method: 'POST' });
            const data = await res.json();
            if (data.valid) {
                setStatus('Το κλειδί δουλεύει. Έτοιμο!', 'success');
                setTimeout(finish, 900);
            } else {
                await saveKey('');   // a failed key is not kept, so this window comes back next time
                setStatus(explain(data.error || ''), 'error');
                keepBtn.hidden = false;
            }
        } catch (err) {
            setStatus('Κάτι δεν πήγε καλά: ' + err.message, 'error');
            keepBtn.hidden = false;
        } finally {
            saveBtn.disabled = false;
        }
    }

    async function keepAnyway() {
        const key = input.value.trim();
        if (!key) return;
        try {
            await saveKey(key);
            finish();
        } catch (err) {
            setStatus('Δεν αποθηκεύτηκε: ' + err.message, 'error');
        }
    }

    document.querySelectorAll('.welcome-choice').forEach(function (el) {
        el.addEventListener('click', function () { pick(el.dataset.service); });
        el.addEventListener('keydown', function (e) {
            if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); pick(el.dataset.service); }
        });
    });
    $('#welcome-eye').addEventListener('click', function () {
        input.type = input.type === 'password' ? 'text' : 'password';
    });
    input.addEventListener('keydown', function (e) { if (e.key === 'Enter') testAndSave(); });
    saveBtn.addEventListener('click', testAndSave);
    keepBtn.addEventListener('click', keepAnyway);
    $('#welcome-later').addEventListener('click', function () { modal.style.display = 'none'; });

    document.addEventListener('DOMContentLoaded', async function () {
        try {
            const res = await fetch('/api/config');
            const cfg = await res.json();
            if (!cfg.api_key_set && !cfg.openai_key_set) {
                pick(cfg.transcription_engine === 'openai' ? 'openai' : 'elevenlabs');
                modal.style.display = 'flex';
                setTimeout(function () { input.focus({ preventScroll: true }); }, 50);
            }
        } catch (e) { /* the yellow warning on the page still says what is missing */ }
    });
})();
