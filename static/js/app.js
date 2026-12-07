/**
 * Soundwaver - Audio Transcription App
 * Frontend JavaScript (multi-file bulk-aware)
 */

// ─── State ────────────────────────────────────
// fileEntries[i] = { file, info, status, transcript, outputPath, error, cost, confidence, duration }
// status one of: pending | processing | done | failed | size_warning
let fileEntries = [];
let pendingTranscript = null;
let pendingOutputPath = null;
let pendingFileEntry = null;  // the entry that triggered a single-file modal
let bulkInProgress = false;

// ─── DOM Elements ─────────────────────────────
const $ = (sel) => document.querySelector(sel);
const audioFileInput = $('#audio-file');
const dropZone = $('#drop-zone');
const fileListSection = $('#file-list-section');
const fileListEl = $('#file-list');
const fileListSummary = $('#file-list-summary');
const bulkOutputToggle = $('#bulk-output-toggle');
const btnTranscribe = $('#btn-transcribe');
const progressSection = $('#progress-section');
const progressBar = $('#progress-bar');
const progressPercent = $('#progress-percent');
const progressEta = $('#progress-eta');
const progressTitle = $('#progress-title');
const progressCurrent = $('#progress-current');
const resultSection = $('#result-section');
const resultStats = $('#result-stats');
const bulkSummaryEl = $('#bulk-summary');
const bulkFailedList = $('#bulk-failed-list');
const apiWarning = $('#api-warning');

// ─── Init ─────────────────────────────────────
document.addEventListener('DOMContentLoaded', () => {
    loadConfig();
    setupEventListeners();
    updateEngineHint();
});

function setupEventListeners() {
    // Drop zone — click to browse
    dropZone.addEventListener('click', (e) => {
        if (e.target.tagName !== 'A') audioFileInput.click();
    });
    $('#link-browse').addEventListener('click', (e) => {
        e.preventDefault();
        e.stopPropagation();
        audioFileInput.click();
    });

    // Drag&drop
    ['dragenter', 'dragover'].forEach(evt => {
        dropZone.addEventListener(evt, (e) => {
            e.preventDefault();
            e.stopPropagation();
            dropZone.classList.add('drag-over');
        });
    });
    ['dragleave', 'drop'].forEach(evt => {
        dropZone.addEventListener(evt, (e) => {
            e.preventDefault();
            e.stopPropagation();
            if (evt === 'dragleave' && e.target !== dropZone) return;
            dropZone.classList.remove('drag-over');
        });
    });
    dropZone.addEventListener('drop', (e) => {
        e.preventDefault();
        const files = Array.from(e.dataTransfer.files || []);
        if (files.length) handleFilesSelected(files);
    });

    // File input
    audioFileInput.addEventListener('change', (e) => {
        const files = Array.from(e.target.files || []);
        if (files.length) handleFilesSelected(files);
        e.target.value = '';  // Allow re-selecting same files
    });

    // Clear all
    $('#btn-clear-files').addEventListener('click', clearAllFiles);

    // Transcribe
    btnTranscribe.addEventListener('click', startTranscription);

    // Engine selector → update hint & diarization availability
    $('#sel-engine').addEventListener('change', updateEngineHint);

    // Diarization toggle → show/hide speakers (και ξαναδιαλέγει μοντέλο OpenAI)
    $('#chk-diarization').addEventListener('change', updateEngineHint);

    // Ευαισθησία ομιλητών: εξήγηση της σύγκρουσης με το «Μέγιστοι Ομιλητές»
    $('#set-diar-sensitivity').addEventListener('change', updateSensitivityHint);

    // Το «πόσο αυστηρά» φαίνεται μόνο όταν η σήμανση είναι ανοιχτή
    $('#set-mark-lowconf').addEventListener('change', updateConfThresholdVisibility);

    // Πάνελ ονομάτων ομιλητών
    $('#btn-apply-speakers').addEventListener('click', () => finishWithSpeakerNames(true));
    $('#btn-skip-speakers').addEventListener('click', () => finishWithSpeakerNames(false));
    $('#btn-close-speakers').addEventListener('click', () => finishWithSpeakerNames(false));

    // Settings
    $('#btn-settings').addEventListener('click', openSettings);
    $('#link-settings').addEventListener('click', (e) => { e.preventDefault(); openSettings(); });
    $('#btn-close-settings').addEventListener('click', closeSettings);
    $('#btn-save-settings').addEventListener('click', saveSettings);
    $('#btn-toggle-key').addEventListener('click', toggleKeyVisibility);
    $('#btn-test-key').addEventListener('click', testApiKey);

    // OpenAI key toggle & test
    $('#btn-toggle-openai-key').addEventListener('click', () => {
        const input = $('#set-openai-key');
        input.type = input.type === 'password' ? 'text' : 'password';
    });
    $('#btn-test-openai-key').addEventListener('click', testOpenAIKey);

    // Overwrite modal
    $('#btn-close-overwrite').addEventListener('click', () => $('#modal-overwrite').style.display = 'none');
    $('#btn-overwrite').addEventListener('click', () => handleOverwrite(true));
    $('#btn-keep-both').addEventListener('click', () => handleOverwrite(false));

    // Size warning modal
    $('#btn-close-size').addEventListener('click', () => $('#modal-size').style.display = 'none');
    $('#btn-compress-no').addEventListener('click', () => {
        $('#modal-size').style.display = 'none';
        resetTranscribeButton();
    });

    // Open file / folder buttons
    $('#btn-open-file').addEventListener('click', () => {
        const path = $('#result-actions').dataset.path;
        if (path) {
            fetch('/api/open-file', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ path })
            });
        }
    });
    $('#btn-open-folder').addEventListener('click', () => {
        const path = $('#result-actions').dataset.path;
        fetch('/api/open-folder', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ path: path || '' })
        });
    });

    // Modal overlay clicks
    $('#modal-settings').addEventListener('click', (e) => {
        if (e.target === $('#modal-settings')) closeSettings();
    });
    $('#modal-overwrite').addEventListener('click', (e) => {
        if (e.target === $('#modal-overwrite')) $('#modal-overwrite').style.display = 'none';
    });
    $('#modal-size').addEventListener('click', (e) => {
        if (e.target === $('#modal-size')) $('#modal-size').style.display = 'none';
    });
}

// ─── Config ───────────────────────────────────
// Οι ρυθμίσεις που ισχύουν τώρα. Τις διαβάζουν η εκτίμηση κόστους και οι βοήθειες.
let config = {};

async function loadConfig() {
    try {
        const res = await fetch('/api/config');
        config = await res.json();

        const engine = config.transcription_engine || 'elevenlabs';
        if (engine === 'openai') {
            apiWarning.style.display = config.openai_key_set ? 'none' : 'flex';
        } else {
            apiWarning.style.display = config.api_key_set ? 'none' : 'flex';
        }

        $('#sel-engine').value = engine;
        $('#sel-language').value = config.default_language || 'el';
        $('#chk-timestamps').checked = config.timestamps_enabled !== false;
        $('#chk-diarization').checked = config.diarization_enabled === true;
        $('#chk-filler-removal').checked = config.filler_removal === true;
        $('#sel-speakers').value = config.max_speakers || 5;
        $('#speakers-group').style.display = config.diarization_enabled ? 'block' : 'none';

        updateEngineHint();
    } catch (err) {
        console.error('Config load error:', err);
    }
}

// ─── File Handling ────────────────────────────
async function handleFilesSelected(files) {
    if (bulkInProgress) return;

    // Filter to only allowed extensions (light client-side check)
    const validExts = new Set(['.mp3','.wav','.m4a','.flac','.ogg','.aac','.wma','.aiff','.mp4','.mkv','.avi','.mov','.webm']);
    const accepted = [];
    for (const f of files) {
        const ext = f.name.toLowerCase().slice(f.name.lastIndexOf('.'));
        if (validExts.has(ext)) accepted.push(f);
    }
    if (!accepted.length) {
        alert('Δεν επιλέχθηκε κανένα έγκυρο αρχείο audio/video.');
        return;
    }

    // De-dupe by name+size against existing entries
    for (const f of accepted) {
        const dup = fileEntries.some(e => e.file.name === f.name && e.file.size === f.size);
        if (dup) continue;
        fileEntries.push({
            file: f,
            info: null,
            status: 'pending',
            transcript: null,
            outputPath: null,
            error: null,
            cost: null,
            confidence: null,
            duration: null
        });
    }

    renderFileList();

    // Fetch info for entries that don't have it yet (sequential to avoid hammering server)
    for (const entry of fileEntries) {
        if (entry.info) continue;
        try {
            const fd = new FormData();
            fd.append('file', entry.file);
            const res = await fetch('/api/file-info', { method: 'POST', body: fd });
            const info = await res.json();
            if (!info.error) {
                entry.info = info;
                renderFileRow(entry);
                updateSummary();
            }
        } catch (err) {
            console.error('File info error:', err);
        }
    }
}

function clearAllFiles() {
    if (bulkInProgress) return;
    fileEntries = [];
    renderFileList();
}

function removeFile(idx) {
    if (bulkInProgress) return;
    fileEntries.splice(idx, 1);
    renderFileList();
}

function renderFileList() {
    fileListEl.innerHTML = '';

    if (!fileEntries.length) {
        fileListSection.style.display = 'none';
        bulkOutputToggle.style.display = 'none';
        btnTranscribe.disabled = true;
        return;
    }

    fileListSection.style.display = 'block';
    bulkOutputToggle.style.display = fileEntries.length > 1 ? 'flex' : 'none';
    btnTranscribe.disabled = false;

    fileEntries.forEach((entry, idx) => {
        const row = document.createElement('div');
        row.className = `file-row ${entry.status || 'pending'}`;
        row.dataset.idx = idx;
        row.innerHTML = renderRowInner(entry);
        const removeBtn = row.querySelector('.btn-remove-file');
        if (removeBtn) {
            removeBtn.addEventListener('click', () => removeFile(idx));
        }
        fileListEl.appendChild(row);
    });

    updateSummary();
    updateTranscribeButtonLabel();
}

function renderRowInner(entry) {
    const dur = entry.info?.duration_formatted || '--:--';
    const size = entry.info ? `${entry.info.size_mb} MB` : '...';
    const statusLabel = {
        pending: 'Σε αναμονή',
        processing: 'Επεξεργασία...',
        done: 'Έτοιμο',
        failed: 'Απέτυχε'
    }[entry.status] || 'Σε αναμονή';

    const safeName = entry.file.name.replace(/[<>&"]/g, c => (
        { '<':'&lt;', '>':'&gt;', '&':'&amp;', '"':'&quot;' }[c]
    ));

    const removeDisabled = bulkInProgress && entry.status !== 'pending';
    return `
        <div class="file-row-name" title="${safeName}">${safeName}</div>
        <div class="file-row-duration">${dur}</div>
        <div class="file-row-size">${size}</div>
        <div class="file-row-status ${entry.status || 'pending'}">${statusLabel}</div>
        <button class="btn-remove-file" type="button" title="Αφαίρεση" ${removeDisabled ? 'disabled' : ''}>
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                <line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/>
            </svg>
        </button>
    `;
}

function renderFileRow(entry) {
    const idx = fileEntries.indexOf(entry);
    if (idx < 0) return;
    const row = fileListEl.querySelector(`.file-row[data-idx="${idx}"]`);
    if (!row) return;
    row.className = `file-row ${entry.status || 'pending'}`;
    row.innerHTML = renderRowInner(entry);
    const removeBtn = row.querySelector('.btn-remove-file');
    if (removeBtn) removeBtn.addEventListener('click', () => removeFile(idx));
}

function updateSummary() {
    const n = fileEntries.length;
    if (!n) {
        fileListSummary.textContent = '--';
        return;
    }
    const totalSec = fileEntries.reduce((acc, e) => acc + (e.info?.duration_seconds || 0), 0);
    const totalMb = fileEntries.reduce((acc, e) => acc + (e.info?.size_mb || 0), 0);
    const dur = formatTotalDuration(totalSec);
    const engine = $('#sel-engine').value;
    const costPreview = estimateCost(totalSec, engine);
    fileListSummary.innerHTML = `
        <strong>${n}</strong> αρχεί${n === 1 ? 'ο' : 'α'} ·
        Σύνολο: <strong>${dur}</strong> (${totalMb.toFixed(1)} MB) ·
        Εκτίμηση κόστους: <strong>${costPreview}</strong>
    `;
}

function updateTranscribeButtonLabel() {
    const n = fileEntries.length;
    if (!n) return;
    const label = n === 1 ? 'Μεταγραφή' : `Μεταγραφή ${n} αρχείων`;
    btnTranscribe.innerHTML = `
        <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
            <path d="M12 1a3 3 0 00-3 3v8a3 3 0 006 0V4a3 3 0 00-3-3z"/>
            <path d="M19 10v2a7 7 0 01-14 0v-2"/>
            <line x1="12" y1="19" x2="12" y2="23"/><line x1="8" y1="23" x2="16" y2="23"/>
        </svg>
        ${label}
    `;
}

function formatTotalDuration(seconds) {
    const s = Math.round(seconds);
    const h = Math.floor(s / 3600);
    const m = Math.floor((s % 3600) / 60);
    const sec = s % 60;
    if (h > 0) return `${h}:${String(m).padStart(2,'0')}:${String(sec).padStart(2,'0')}`;
    return `${m}:${String(sec).padStart(2,'0')}`;
}

// Τιμές ανά λεπτό, επαληθευμένες 2026-09-03
const OPENAI_RATES = {
    'gpt-transcribe': 0.0045,
    'gpt-4o-transcribe': 0.006,
    'gpt-4o-mini-transcribe': 0.003,
    'gpt-4o-transcribe-diarize': 0.006,
    'whisper-1': 0.006
};

// Ποιο μοντέλο OpenAI θα τρέξει. Ίδια λογική με το backend.
function pickOpenAIModel() {
    const choice = (config && config.openai_model) || 'auto';
    if (choice && choice !== 'auto') return choice;
    const diarize = $('#chk-diarization') ? $('#chk-diarization').checked
                                          : !!(config && config.diarization_enabled);
    return diarize ? 'gpt-4o-transcribe-diarize' : 'gpt-transcribe';
}

function estimateCost(durationSec, engine) {
    const minutes = durationSec / 60;
    if (engine === 'openai') {
        const rate = OPENAI_RATES[pickOpenAIModel()] || 0.006;
        // 4 δεκαδικά, ίδια μορφή με το backend
        return `$${(minutes * rate).toFixed(4)}`;
    }
    let out = `${Math.round(minutes * 96).toLocaleString('el-GR')} credits`;
    if (config && config.keyterms && config.keyterms.length) {
        out += ` (+$${(minutes * 0.05 / 60).toFixed(4)} λεξικό)`;
    }
    return out;
}

// ─── Transcription Dispatch ──────────────────
async function startTranscription() {
    if (!fileEntries.length || bulkInProgress) return;

    const isBulk = fileEntries.length > 1;
    if (isBulk) {
        return bulkTranscribe();
    }
    return singleTranscribe();
}

// ─── Single-File Path ───────────────────────
async function singleTranscribe() {
    const entry = fileEntries[0];
    entry.status = 'processing';
    renderFileRow(entry);

    btnTranscribe.disabled = true;
    btnTranscribe.classList.add('loading');
    btnTranscribe.innerHTML = `
        <svg class="loading-pulse" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
            <path d="M12 1a3 3 0 00-3 3v8a3 3 0 006 0V4a3 3 0 00-3-3z"/>
            <path d="M19 10v2a7 7 0 01-14 0v-2"/>
        </svg>
        Μεταγραφή...
    `;

    progressSection.style.display = 'block';
    progressTitle.textContent = 'Μεταγραφή σε εξέλιξη...';
    progressCurrent.style.display = 'none';
    resultSection.style.display = 'none';
    bulkSummaryEl.style.display = 'none';
    resultStats.style.display = 'grid';
    simulateProgress();

    setTimeout(() => progressSection.scrollIntoView({ behavior: 'smooth', block: 'center' }), 100);

    const formData = buildFormData(entry.file, { bulk_mode: false });

    try {
        const res = await fetch('/api/transcribe', { method: 'POST', body: formData });
        const data = await res.json();
        stopProgress();

        if (data.error) {
            entry.status = 'failed';
            entry.error = data.error;
            renderFileRow(entry);
            showError(data.error);
            return;
        }

        if (data.status === 'size_warning') {
            $('#size-message').textContent = data.message;
            $('#modal-size').style.display = 'flex';
            $('#btn-compress-yes').onclick = async () => {
                $('#modal-size').style.display = 'none';
                await compressAndTranscribe(entry);
            };
            resetTranscribeButton();
            return;
        }

        if (data.status === 'need_speaker_names') {
            pendingTranscript = data.transcript;
            pendingOutputPath = data.output_path;
            pendingFileEntry = entry;
            showResult(data);
            askSpeakerNames(data.speakers || [], entry);
            return;
        }

        if (data.status === 'confirm_overwrite') {
            pendingTranscript = data.transcript;
            pendingOutputPath = data.output_path;
            pendingFileEntry = entry;
            showResult(data);
            $('#overwrite-message').textContent = `Το αρχείο "${data.output_path.split('\\').pop()}" υπάρχει ήδη. Τι θέλεις να κάνεις;`;
            $('#modal-overwrite').style.display = 'flex';
            return;
        }

        entry.status = 'done';
        entry.outputPath = data.output_path;
        entry.transcript = data.transcript;
        entry.cost = data.cost;
        entry.confidence = data.confidence;
        renderFileRow(entry);
        showResult(data);
        playSound('success');

    } catch (err) {
        stopProgress();
        entry.status = 'failed';
        entry.error = err.message;
        renderFileRow(entry);
        showError(`Σφάλμα σύνδεσης: ${err.message}`);
    }
}

async function compressAndTranscribe(entry) {
    btnTranscribe.disabled = true;
    btnTranscribe.classList.add('loading');
    btnTranscribe.innerHTML = `
        <svg class="loading-pulse" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
            <path d="M12 1a3 3 0 00-3 3v8a3 3 0 006 0V4a3 3 0 00-3-3z"/>
            <path d="M19 10v2a7 7 0 01-14 0v-2"/>
        </svg>
        Συμπίεση + Μεταγραφή...
    `;

    progressSection.style.display = 'block';
    progressTitle.textContent = 'Συμπίεση + Μεταγραφή σε εξέλιξη...';
    progressEta.textContent = 'Συμπίεση σε εξέλιξη...';
    simulateProgress();

    const formData = buildFormData(entry.file, { bulk_mode: false });

    try {
        const res = await fetch('/api/compress-and-transcribe', { method: 'POST', body: formData });
        const data = await res.json();
        stopProgress();

        if (data.error) {
            entry.status = 'failed';
            entry.error = data.error;
            renderFileRow(entry);
            showError(data.error);
            return;
        }

        if (data.status === 'need_speaker_names') {
            pendingTranscript = data.transcript;
            pendingOutputPath = data.output_path;
            pendingFileEntry = entry;
            showResult(data);
            askSpeakerNames(data.speakers || [], entry);
            return;
        }

        if (data.status === 'confirm_overwrite') {
            pendingTranscript = data.transcript;
            pendingOutputPath = data.output_path;
            pendingFileEntry = entry;
            showResult(data);
            $('#overwrite-message').textContent = `Το αρχείο "${data.output_path.split('\\').pop()}" υπάρχει ήδη. Τι θέλεις να κάνεις;`;
            $('#modal-overwrite').style.display = 'flex';
            return;
        }

        entry.status = 'done';
        entry.outputPath = data.output_path;
        entry.transcript = data.transcript;
        renderFileRow(entry);
        showResult(data);
        playSound('success');

    } catch (err) {
        stopProgress();
        entry.status = 'failed';
        entry.error = err.message;
        renderFileRow(entry);
        showError(`Σφάλμα: ${err.message}`);
    }
}

// ─── Bulk Path ───────────────────────────────
async function bulkTranscribe() {
    bulkInProgress = true;
    const total = fileEntries.length;
    const outputMode = document.querySelector('input[name="bulk-output-mode"]:checked')?.value || 'combined';
    const isCombined = outputMode === 'combined';

    // UI lock
    btnTranscribe.disabled = true;
    btnTranscribe.classList.add('loading');

    progressSection.style.display = 'block';
    progressTitle.textContent = `Bulk μεταγραφή: 0/${total}`;
    progressCurrent.style.display = 'block';
    progressBar.style.width = '0%';
    progressPercent.textContent = '0%';
    progressEta.textContent = '';
    progressCurrent.innerHTML = '<strong>Έναρξη...</strong>';
    resultSection.style.display = 'none';

    // Reset all to pending and re-render so remove buttons get disabled
    for (const e of fileEntries) {
        if (e.status !== 'done') e.status = 'pending';
    }
    renderFileList();

    setTimeout(() => progressSection.scrollIntoView({ behavior: 'smooth', block: 'center' }), 100);

    const successes = [];
    const failures = [];
    const skipSave = isCombined;  // For combined mode, don't save individual files

    for (let i = 0; i < fileEntries.length; i++) {
        const entry = fileEntries[i];
        // Skip already-done entries (e.g. user re-ran after a partial batch)
        if (entry.status === 'done' && entry.transcript) {
            successes.push(entry);
            continue;
        }

        entry.status = 'processing';
        renderFileRow(entry);

        const completed = i;
        progressTitle.textContent = `Bulk μεταγραφή: ${completed + 1}/${total}`;
        progressCurrent.innerHTML = `Επεξεργασία <strong>${escapeHtml(entry.file.name)}</strong> (${i + 1} από ${total})`;
        const baseProgress = (completed / total) * 100;
        progressBar.style.width = `${baseProgress}%`;
        progressPercent.textContent = `${Math.round(baseProgress)}%`;

        try {
            const formData = buildFormData(entry.file, {
                bulk_mode: true,
                skip_save: skipSave,
                auto_open: false  // never per-file in bulk
            });

            const res = await fetch('/api/transcribe', { method: 'POST', body: formData });
            const data = await res.json();

            if (data.error) {
                throw new Error(data.error);
            }
            if (data.status !== 'success') {
                throw new Error(`Απρόσμενη απόκριση: ${data.status}`);
            }

            entry.status = 'done';
            entry.transcript = data.transcript;
            entry.outputPath = data.output_path;
            entry.cost = data.cost;
            entry.confidence = data.confidence;
            renderFileRow(entry);
            successes.push(entry);
        } catch (err) {
            entry.status = 'failed';
            entry.error = err.message || String(err);
            renderFileRow(entry);
            failures.push(entry);
        }

        const doneProgress = ((i + 1) / total) * 100;
        progressBar.style.width = `${doneProgress}%`;
        progressPercent.textContent = `${Math.round(doneProgress)}%`;
    }

    // Final progress
    progressBar.style.width = '100%';
    progressPercent.textContent = '100%';
    progressEta.textContent = 'Ολοκληρώθηκε!';
    progressCurrent.style.display = 'none';

    // Combined output assembly
    let combinedPath = null;
    if (isCombined && successes.length) {
        try {
            const payload = {
                transcripts: successes.map(e => ({
                    filename: e.file.name,
                    transcript: e.transcript
                })),
                auto_open: true
            };
            const res = await fetch('/api/save-combined', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload)
            });
            const data = await res.json();
            if (data.error) {
                showError(`Συνένωση απέτυχε: ${data.error}`);
            } else {
                combinedPath = data.output_path;
            }
        } catch (err) {
            showError(`Συνένωση απέτυχε: ${err.message}`);
        }
    }

    bulkInProgress = false;
    btnTranscribe.classList.remove('loading');
    btnTranscribe.disabled = false;
    updateTranscribeButtonLabel();
    renderFileList();  // re-enable remove buttons

    showBulkResult(successes, failures, combinedPath, isCombined);
    playSound(failures.length === 0 ? 'success' : 'error');
}

function buildFormData(file, opts = {}) {
    const fd = new FormData();
    fd.append('file', file);
    fd.append('engine', $('#sel-engine').value);
    fd.append('language', $('#sel-language').value);
    fd.append('timestamps', $('#chk-timestamps').checked);
    fd.append('diarization', $('#chk-diarization').checked);
    fd.append('filler_removal', $('#chk-filler-removal').checked);
    fd.append('max_speakers', $('#sel-speakers').value);
    if (opts.bulk_mode) fd.append('bulk_mode', 'true');
    if (opts.skip_save) fd.append('skip_save', 'true');
    if (opts.auto_open !== undefined) fd.append('auto_open', String(opts.auto_open));
    return fd;
}

// ─── Result Rendering ───────────────────────
function showResult(data) {
    progressBar.style.width = '100%';
    progressPercent.textContent = '100%';
    progressEta.textContent = 'Ολοκληρώθηκε!';

    resultSection.style.display = 'block';
    bulkSummaryEl.style.display = 'none';
    resultStats.style.display = 'grid';
    $('#result-title').textContent = 'Αποτέλεσμα';

    const accuracyEl = $('#result-accuracy');
    if (data.confidence !== null && data.confidence !== undefined) {
        accuracyEl.textContent = `${data.confidence}%`;
        accuracyEl.classList.add('accuracy');
    } else {
        accuracyEl.textContent = 'N/A';
    }

    $('#result-cost').textContent = data.cost;

    const outputPath = data.output_path || '';
    const outputFile = outputPath ? outputPath.split('\\').pop() : '--';
    $('#result-file').textContent = outputFile;

    const pathEl = $('#result-path');
    if (pathEl && outputPath) {
        pathEl.textContent = outputPath;
        pathEl.style.display = 'block';
    }

    const actionsEl = $('#result-actions');
    if (actionsEl) {
        if (outputPath && data.status === 'success') {
            actionsEl.style.display = 'flex';
            actionsEl.dataset.path = outputPath;
        } else {
            actionsEl.style.display = 'none';
        }
    }

    const msgEl = $('#result-message');
    if (data.status === 'success') {
        msgEl.className = 'result-message success';
        let msg = 'Η μεταγραφή αποθηκεύτηκε επιτυχώς.';
        if (data.converted_from_video) msg += ' (Video → Audio μετατροπή)';
        if (data.compressed) msg += ' (Συμπίεση σε MP3)';
        msgEl.textContent = msg;
    }

    resetTranscribeButton();
    resultSection.scrollIntoView({ behavior: 'smooth' });
}

function showBulkResult(successes, failures, combinedPath, isCombined) {
    resultSection.style.display = 'block';
    resultStats.style.display = 'none';  // hide single-file stats grid
    bulkSummaryEl.style.display = 'block';
    $('#result-title').textContent = isCombined ? 'Bulk Μεταγραφή — Combined' : 'Bulk Μεταγραφή — Πολλά αρχεία';

    $('#bulk-success-count').textContent = successes.length;
    $('#bulk-failed-count').textContent = failures.length;

    // Total cost: sum if all same unit (credits OR dollars). Otherwise show "mixed".
    const totalCostStr = computeTotalCost(successes);
    $('#bulk-total-cost').textContent = totalCostStr;

    // Failed list
    if (failures.length) {
        let html = '<div class="bulk-failed-list-title">Αρχεία που απέτυχαν:</div>';
        for (const f of failures) {
            html += `<div class="bulk-failed-item"><strong>${escapeHtml(f.file.name)}</strong> — ${escapeHtml(f.error || 'άγνωστο σφάλμα')}</div>`;
        }
        bulkFailedList.innerHTML = html;
        bulkFailedList.style.display = 'block';
    } else {
        bulkFailedList.style.display = 'none';
    }

    // Output path & actions
    const actionsEl = $('#result-actions');
    const pathEl = $('#result-path');
    let displayPath = '';
    if (isCombined && combinedPath) {
        displayPath = combinedPath;
    } else if (!isCombined && successes.length) {
        // Show folder of first success (all in same folder)
        displayPath = successes[0].outputPath || '';
    }

    if (displayPath) {
        pathEl.textContent = displayPath;
        pathEl.style.display = 'block';
        actionsEl.dataset.path = displayPath;
        actionsEl.style.display = 'flex';
        // For separate mode: hide "Open file" button (would only open the first one), show only folder
        $('#btn-open-file').style.display = (isCombined && combinedPath) ? 'inline-flex' : 'none';
    } else {
        pathEl.style.display = 'none';
        actionsEl.style.display = 'none';
    }

    // Message
    const msgEl = $('#result-message');
    if (successes.length && !failures.length) {
        msgEl.className = 'result-message success';
        msgEl.textContent = isCombined
            ? `Όλα τα ${successes.length} αρχεία ενώθηκαν σε ένα notepad.`
            : `Αποθηκεύτηκαν ${successes.length} ξεχωριστά transcripts στον φάκελο εξόδου.`;
    } else if (successes.length && failures.length) {
        msgEl.className = 'result-message';
        msgEl.style.background = 'rgba(251, 191, 36, 0.1)';
        msgEl.style.borderColor = 'rgba(251, 191, 36, 0.3)';
        msgEl.style.color = 'var(--warning)';
        msgEl.textContent = `${successes.length}/${successes.length + failures.length} ολοκληρώθηκαν επιτυχώς. ${failures.length} απέτυχαν (δες παραπάνω).`;
    } else {
        msgEl.className = 'result-message error';
        msgEl.textContent = 'Όλα τα αρχεία απέτυχαν στη μεταγραφή. Έλεγξε API key και αρχεία.';
    }

    resetTranscribeButton();
    resultSection.scrollIntoView({ behavior: 'smooth' });
}

function computeTotalCost(entries) {
    if (!entries.length) return '--';
    let totalCredits = 0;
    let totalDollars = 0;
    let hasCredits = false;
    let hasDollars = false;
    for (const e of entries) {
        if (!e.cost) continue;
        if (e.cost.includes('credits')) {
            const num = parseInt(e.cost.replace(/[^0-9]/g, ''), 10);
            if (!isNaN(num)) {
                totalCredits += num;
                hasCredits = true;
            }
        } else if (e.cost.startsWith('$')) {
            const num = parseFloat(e.cost.replace('$', ''));
            if (!isNaN(num)) {
                totalDollars += num;
                hasDollars = true;
            }
        }
    }
    if (hasCredits && hasDollars) {
        return `${totalCredits.toLocaleString('el-GR')} credits + $${totalDollars.toFixed(3)}`;
    }
    if (hasCredits) return `${totalCredits.toLocaleString('el-GR')} credits`;
    if (hasDollars) return `$${totalDollars.toFixed(3)}`;
    return '--';
}

function showError(message) {
    resultSection.style.display = 'block';
    bulkSummaryEl.style.display = 'none';
    resultStats.style.display = 'grid';
    $('#result-accuracy').textContent = '--';
    $('#result-cost').textContent = '--';
    $('#result-file').textContent = '--';

    const msgEl = $('#result-message');
    msgEl.className = 'result-message error';
    msgEl.textContent = `Σφάλμα: ${message}`;

    resetTranscribeButton();
    playSound('error');
}

function resetTranscribeButton() {
    btnTranscribe.disabled = !fileEntries.length;
    btnTranscribe.classList.remove('loading');
    updateTranscribeButtonLabel();
}

function escapeHtml(s) {
    return String(s).replace(/[<>&"]/g, c => (
        { '<':'&lt;', '>':'&gt;', '&':'&amp;', '"':'&quot;' }[c]
    ));
}

// ─── Progress Simulation ──────────────────────
let progressInterval = null;
let progressValue = 0;

function simulateProgress() {
    progressValue = 0;
    progressBar.style.width = '0%';
    progressPercent.textContent = '0%';

    const startTime = Date.now();
    progressInterval = setInterval(() => {
        if (progressValue < 30) progressValue += 2;
        else if (progressValue < 60) progressValue += 1;
        else if (progressValue < 85) progressValue += 0.5;
        else if (progressValue < 92) progressValue += 0.2;

        progressBar.style.width = `${Math.min(progressValue, 92)}%`;
        progressPercent.textContent = `${Math.round(Math.min(progressValue, 92))}%`;

        const elapsed = (Date.now() - startTime) / 1000;
        if (progressValue > 10 && progressValue < 90) {
            const totalEstimate = elapsed / (progressValue / 100);
            const remaining = Math.max(0, totalEstimate - elapsed);
            if (remaining > 60) {
                progressEta.textContent = `Εκτιμώμενος χρόνος: ~${Math.ceil(remaining / 60)} λεπτά`;
            } else {
                progressEta.textContent = `Εκτιμώμενος χρόνος: ~${Math.ceil(remaining)} δευτερόλεπτα`;
            }
        }
    }, 500);
}

function stopProgress() {
    if (progressInterval) {
        clearInterval(progressInterval);
        progressInterval = null;
    }
}

// ─── Overwrite Handling ───────────────────────
// ─── Ονόματα ομιλητών ─────────────────────────
function askSpeakerNames(speakers, entry) {
    const box = $('#speaker-inputs');
    box.innerHTML = '';
    speakers.forEach(label => {
        const row = document.createElement('div');
        row.className = 'settings-group';
        const lbl = document.createElement('label');
        lbl.setAttribute('for', `speaker-name-${label}`);
        lbl.textContent = `Ομιλητής ${label}`;
        const inp = document.createElement('input');
        inp.type = 'text';
        inp.className = 'input-text';
        inp.id = `speaker-name-${label}`;
        inp.dataset.speaker = label;
        inp.placeholder = `Άφησέ το κενό για να μείνει "${label}"`;
        row.appendChild(lbl);
        row.appendChild(inp);
        box.appendChild(row);
    });
    $('#modal-speakers').style.display = 'flex';
    const first = box.querySelector('input');
    if (first) first.focus();
}

async function finishWithSpeakerNames(useNames) {
    $('#modal-speakers').style.display = 'none';
    if (!pendingTranscript || !pendingOutputPath) return;

    const names = {};
    if (useNames) {
        $('#speaker-inputs').querySelectorAll('input').forEach(inp => {
            const v = inp.value.trim();
            if (v) names[inp.dataset.speaker] = v;
        });
    }

    try {
        const res = await fetch('/api/save-transcript', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                output_path: pendingOutputPath,
                transcript: pendingTranscript,
                overwrite: false,
                speaker_names: names
            })
        });
        const data = await res.json();

        if (data.error) {
            showError(data.error);
            return;
        }

        if (data.transcript) pendingTranscript = data.transcript;

        const msgEl = $('#result-message');
        msgEl.className = 'result-message success';
        msgEl.textContent = `Αποθηκεύτηκε ως: ${data.output_path.split('\\').pop()}`;
        $('#result-file').textContent = data.output_path.split('\\').pop();

        const actionsEl = $('#result-actions');
        if (actionsEl) {
            actionsEl.style.display = 'flex';
            actionsEl.dataset.path = data.output_path;
        }

        if (pendingFileEntry) {
            pendingFileEntry.status = 'done';
            pendingFileEntry.outputPath = data.output_path;
            pendingFileEntry.transcript = pendingTranscript;
            renderFileRow(pendingFileEntry);
        }
        playSound('success');
    } catch (err) {
        showError(`Σφάλμα αποθήκευσης: ${err.message}`);
    }
}

async function handleOverwrite(overwrite) {
    $('#modal-overwrite').style.display = 'none';
    if (!pendingTranscript || !pendingOutputPath) return;

    try {
        const res = await fetch('/api/save-transcript', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                output_path: pendingOutputPath,
                transcript: pendingTranscript,
                overwrite: overwrite
            })
        });
        const data = await res.json();

        if (data.error) {
            showError(data.error);
        } else {
            const msgEl = $('#result-message');
            msgEl.className = 'result-message success';
            msgEl.textContent = overwrite
                ? 'Το αρχείο αντικαταστάθηκε επιτυχώς.'
                : `Αποθηκεύτηκε ως: ${data.output_path.split('\\').pop()}`;
            $('#result-file').textContent = data.output_path.split('\\').pop();

            if (pendingFileEntry) {
                pendingFileEntry.status = 'done';
                pendingFileEntry.outputPath = data.output_path;
                renderFileRow(pendingFileEntry);
            }
            playSound('success');
        }
    } catch (err) {
        showError(err.message);
    }

    pendingTranscript = null;
    pendingOutputPath = null;
    pendingFileEntry = null;
}

// ─── Settings ─────────────────────────────────
async function openSettings() {
    const modal = $('#modal-settings');
    try {
        const res = await fetch('/api/config');
        config = await res.json();

        $('#set-engine').value = config.transcription_engine || 'elevenlabs';
        $('#set-apikey').value = '';
        $('#set-apikey').placeholder = config.api_key_set ? `Τρέχον: ${config.api_key_masked}` : 'Επικόλλησε το API key...';
        $('#set-openai-key').value = '';
        $('#set-openai-key').placeholder = config.openai_key_set ? `Τρέχον: ${config.openai_key_masked}` : 'Επικόλλησε το OpenAI API key...';
        $('#set-output').value = config.output_folder || '';
        $('#set-language').value = config.default_language || 'el';
        $('#set-model').value = config.model_version || 'scribe_v2';
        $('#set-timestamps').checked = config.timestamps_enabled !== false;
        $('#set-diarization').checked = config.diarization_enabled === true;
        $('#set-filler-removal').checked = config.filler_removal === true;
        $('#set-autoopen').checked = config.auto_open_notepad !== false;
        $('#set-compress').checked = config.auto_compress !== false;
        $('#set-maxspeakers').value = config.max_speakers || 5;

        // ── Νέα πεδία ──
        $('#set-openai-model').value = config.openai_model || 'auto';
        $('#set-keyterms').value = (config.keyterms || []).join('\n');
        const extras = config.extra_formats || [];
        ['srt', 'docx', 'pdf', 'html'].forEach(f => {
            const el = $(`#set-fmt-${f}`);
            if (el) el.checked = extras.includes(f);
        });
        $('#set-mark-lowconf').checked = config.mark_low_confidence === true;
        $('#set-conf-threshold').value = config.confidence_threshold || 0.5;
        $('#set-diar-sensitivity').value = config.diarization_sensitivity || 'auto';
        $('#set-speaker-rename').checked = config.speaker_rename === true;
        updateSensitivityHint();
        updateConfThresholdVisibility();

        $('#key-status').textContent = '';
        $('#openai-key-status').textContent = '';
    } catch (err) {
        console.error('Settings load error:', err);
    }

    modal.style.display = 'flex';
}

function closeSettings() { $('#modal-settings').style.display = 'none'; }

async function saveSettings() {
    const data = {
        transcription_engine: $('#set-engine').value,
        output_folder: $('#set-output').value,
        default_language: $('#set-language').value,
        model_version: $('#set-model').value,
        timestamps_enabled: $('#set-timestamps').checked,
        diarization_enabled: $('#set-diarization').checked,
        filler_removal: $('#set-filler-removal').checked,
        auto_open_notepad: $('#set-autoopen').checked,
        auto_compress: $('#set-compress').checked,
        max_speakers: parseInt($('#set-maxspeakers').value),
        // ── Νέα ──
        openai_model: $('#set-openai-model').value,
        keyterms: $('#set-keyterms').value,
        extra_formats: ['srt', 'docx', 'pdf', 'html'].filter(f => {
            const el = $(`#set-fmt-${f}`);
            return el && el.checked;
        }),
        mark_low_confidence: $('#set-mark-lowconf').checked,
        confidence_threshold: parseFloat($('#set-conf-threshold').value) || 0.5,
        diarization_sensitivity: $('#set-diar-sensitivity').value,
        speaker_rename: $('#set-speaker-rename').checked
    };
    const newKey = $('#set-apikey').value.trim();
    if (newKey) data.api_key = newKey;
    const newOpenAIKey = $('#set-openai-key').value.trim();
    if (newOpenAIKey) data.openai_api_key = newOpenAIKey;

    try {
        const res = await fetch('/api/config', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(data)
        });
        const result = await res.json();
        if (result.status === 'ok') {
            closeSettings();
            loadConfig();
        }
    } catch (err) {
        console.error('Settings save error:', err);
    }
}

function toggleKeyVisibility() {
    const input = $('#set-apikey');
    input.type = input.type === 'password' ? 'text' : 'password';
}

async function testApiKey() {
    const statusEl = $('#key-status');
    statusEl.textContent = 'Δοκιμή...';
    statusEl.className = 'settings-hint';

    const newKey = $('#set-apikey').value.trim();
    if (newKey) {
        await fetch('/api/config', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ api_key: newKey })
        });
    }

    try {
        const res = await fetch('/api/test-key', { method: 'POST' });
        const data = await res.json();
        if (data.valid) {
            statusEl.textContent = 'API key έγκυρο!';
            statusEl.className = 'settings-hint success';
        } else {
            statusEl.textContent = `Μη έγκυρο: ${data.error}`;
            statusEl.className = 'settings-hint error';
        }
    } catch (err) {
        statusEl.textContent = `Σφάλμα: ${err.message}`;
        statusEl.className = 'settings-hint error';
    }
}

// ─── Engine Hints ─────────────────────────────
function updateEngineHint() {
    const engine = $('#sel-engine').value;
    const hintEl = $('#engine-hint');
    const diarizeCheckbox = $('#chk-diarization');

    if (engine === 'openai') {
        // Το OpenAI αναγνωρίζει πια ομιλητές, με το μοντέλο diarize.
        diarizeCheckbox.disabled = false;
        const model = pickOpenAIModel();
        const rate = OPENAI_RATES[model] || 0.006;
        const speakers = model === 'gpt-4o-transcribe-diarize'
            ? 'με αναγνώριση ομιλητών'
            : 'χωρίς αναγνώριση ομιλητών';
        hintEl.textContent = `${model}: $${rate}/λεπτό, ${speakers}`;
        hintEl.className = 'engine-hint';
        $('#speakers-group').style.display = 'none';  // ορίζεται από το μοντέλο
    } else {
        hintEl.textContent = 'Scribe v2: $0.22/ώρα, πλήρης υποστήριξη ομιλητών';
        hintEl.className = 'engine-hint';
        diarizeCheckbox.disabled = false;
        $('#speakers-group').style.display = diarizeCheckbox.checked ? 'block' : 'none';
    }
    updateSummary();  // cost preview depends on engine
}

function updateConfThresholdVisibility() {
    const group = $('#conf-threshold-group');
    const toggle = $('#set-mark-lowconf');
    if (group && toggle) group.hidden = !toggle.checked;
}

// Το «Μέγιστοι Ομιλητές» παύει να ισχύει όταν διαλέξεις μη αυτόματη ευαισθησία.
function updateSensitivityHint() {
    const el = $('#set-diar-sensitivity');
    const hint = $('#diar-sensitivity-hint');
    if (!el || !hint) return;
    hint.textContent = el.value === 'auto'
        ? 'Το σύστημα αποφασίζει μόνο του. Ισχύει το «Μέγιστοι Ομιλητές».'
        : 'Προσοχή: με αυτή την επιλογή το «Μέγιστοι Ομιλητές» αγνοείται.';
}

async function testOpenAIKey() {
    const statusEl = $('#openai-key-status');
    statusEl.textContent = 'Δοκιμή...';
    statusEl.className = 'settings-hint';

    const newKey = $('#set-openai-key').value.trim();
    if (newKey) {
        await fetch('/api/config', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ openai_api_key: newKey })
        });
    }

    try {
        const res = await fetch('/api/test-openai-key', { method: 'POST' });
        const data = await res.json();
        if (data.valid) {
            statusEl.textContent = data.message;
            statusEl.className = 'settings-hint success';
        } else {
            statusEl.textContent = `Μη έγκυρο: ${data.error}`;
            statusEl.className = 'settings-hint error';
        }
    } catch (err) {
        statusEl.textContent = `Σφάλμα: ${err.message}`;
        statusEl.className = 'settings-hint error';
    }
}

// ─── Sound Alerts ─────────────────────────────
function playSound(type) {
    try {
        const audio = $(`#sound-${type}`);
        if (audio) {
            audio.currentTime = 0;
            audio.play().catch(() => generateBeep(type));
        } else {
            generateBeep(type);
        }
    } catch (e) {
        generateBeep(type);
    }
}

function generateBeep(type) {
    try {
        const ctx = new (window.AudioContext || window.webkitAudioContext)();
        const oscillator = ctx.createOscillator();
        const gainNode = ctx.createGain();
        oscillator.connect(gainNode);
        gainNode.connect(ctx.destination);

        if (type === 'success') {
            oscillator.frequency.setValueAtTime(523, ctx.currentTime);
            oscillator.frequency.setValueAtTime(659, ctx.currentTime + 0.15);
            oscillator.frequency.setValueAtTime(784, ctx.currentTime + 0.3);
            gainNode.gain.setValueAtTime(0.3, ctx.currentTime);
            gainNode.gain.exponentialRampToValueAtTime(0.01, ctx.currentTime + 0.5);
            oscillator.start(ctx.currentTime);
            oscillator.stop(ctx.currentTime + 0.5);
        } else {
            oscillator.frequency.setValueAtTime(300, ctx.currentTime);
            oscillator.frequency.setValueAtTime(200, ctx.currentTime + 0.2);
            gainNode.gain.setValueAtTime(0.3, ctx.currentTime);
            gainNode.gain.exponentialRampToValueAtTime(0.01, ctx.currentTime + 0.4);
            oscillator.start(ctx.currentTime);
            oscillator.stop(ctx.currentTime + 0.4);
        }
    } catch (e) {
        // No audio support, silent fail
    }
}
