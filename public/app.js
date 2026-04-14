'use strict';

// ─── Configurazione marked.js ─────────────────────────────────────────────────
marked.setOptions({
  breaks: true,
  gfm: true,
});

// ─── Stato globale ────────────────────────────────────────────────────────────
const state = {
  currentFile: null,
  allData: null,
  filteredData: null,
  chatHistory: [],
  runningAnalysis: false,
};

// ─── Init ─────────────────────────────────────────────────────────────────────
document.addEventListener('DOMContentLoaded', () => {
  loadFiles();
  bindTabs();
  bindControls();
  bindChat();
  bindUpload();
  bindChatToggle();
});

// ─── File list ────────────────────────────────────────────────────────────────
async function loadFiles() {
  try {
    const files = await fetch('/api/files').then(r => r.json());
    const sel = document.getElementById('file-select');
    sel.innerHTML = '<option value="">— Seleziona file —</option>';
    files.forEach(f => {
      const opt = document.createElement('option');
      opt.value = f.name;
      opt.textContent = f.name + (f.location === 'root' ? '  (root)' : '');
      sel.appendChild(opt);
    });
    if (files.length === 1) {
      sel.value = files[0].name;
      document.getElementById('load-data').disabled = false;
    }
  } catch (e) {
    console.error('Errore caricamento file:', e);
  }
}

// ─── Chat toggle ──────────────────────────────────────────────────────────────
function bindChatToggle() {
  const panel  = document.getElementById('right-panel');
  const toggle = document.getElementById('right-toggle');
  toggle.addEventListener('click', () => {
    const expanded = panel.classList.toggle('expanded');
    toggle.textContent = expanded ? '⤡' : '⤢';
    toggle.title = expanded ? 'Riduci' : 'Espandi';
  });
}

function expandChat() {
  const panel  = document.getElementById('right-panel');
  const toggle = document.getElementById('right-toggle');
  panel.classList.add('expanded');
  toggle.textContent = '⤡';
  toggle.title = 'Riduci';
}

// ─── Upload file ──────────────────────────────────────────────────────────────
function bindUpload() {
  document.getElementById('file-upload').addEventListener('change', async (e) => {
    const file = e.target.files[0];
    if (!file) return;

    const statusEl = document.getElementById('upload-status');
    statusEl.style.display = '';
    statusEl.className = 'upload-status uploading';
    statusEl.textContent = `⏳ Caricamento ${file.name}…`;

    try {
      const form = new FormData();
      form.append('file', file);
      const res = await fetch('/api/upload', { method: 'POST', body: form });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || 'Errore upload');

      statusEl.className = 'upload-status success';
      statusEl.textContent = `✓ ${data.name} caricato`;
      await loadFiles();

      // Seleziona automaticamente il file appena caricato
      document.getElementById('file-select').value = data.name;
      document.getElementById('load-data').disabled = false;

      setTimeout(() => { statusEl.style.display = 'none'; }, 3000);
    } catch (err) {
      statusEl.className = 'upload-status error';
      statusEl.textContent = `✗ ${err.message}`;
    }

    e.target.value = ''; // reset input
  });
}

// ─── Tab navigation ───────────────────────────────────────────────────────────
function bindTabs() {
  document.querySelectorAll('.tab-btn').forEach(btn => {
    btn.addEventListener('click', () => {
      document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
      document.querySelectorAll('.tab-panel').forEach(p => p.classList.remove('active'));
      btn.classList.add('active');
      document.getElementById('panel-' + btn.dataset.tab).classList.add('active');
    });
  });
}

// ─── Sidebar controls ─────────────────────────────────────────────────────────
function bindControls() {
  const fileSelect = document.getElementById('file-select');
  const loadBtn    = document.getElementById('load-data');
  const reloadBtn  = document.getElementById('reload-files');

  fileSelect.addEventListener('change', () => {
    loadBtn.disabled = !fileSelect.value;
  });

  reloadBtn.addEventListener('click', loadFiles);

  loadBtn.addEventListener('click', async () => {
    await loadData();
  });

  // Quick sidebar buttons
  document.querySelectorAll('.btn-analysis').forEach(btn => {
    btn.addEventListener('click', () => {
      const type = btn.dataset.type;
      switchTab(type);
      runAnalysis(type);
    });
  });

  // Run buttons inside panels
  document.querySelectorAll('.btn-run').forEach(btn => {
    btn.addEventListener('click', () => runAnalysis(btn.dataset.type));
  });

  // Analizza tutto
  document.getElementById('analyze-all').addEventListener('click', analyzeAll);
}

// ─── Carica dati ──────────────────────────────────────────────────────────────
async function loadData() {
  const file     = document.getElementById('file-select').value;
  const dateFrom = document.getElementById('date-from').value;
  const dateTo   = document.getElementById('date-to').value;

  if (!file) return alert('Seleziona un file prima.');

  document.getElementById('load-data').textContent = '⏳ Caricamento…';
  document.getElementById('load-data').disabled = true;

  try {
    const params = new URLSearchParams({ file });
    if (dateFrom) params.set('dateFrom', dateFrom);
    if (dateTo)   params.set('dateTo', dateTo);

    const res = await fetch(`/api/data?${params}`);
    if (!res.ok) throw new Error((await res.json()).error || 'Errore server');
    const result = await res.json();

    state.currentFile = file;
    state.allData     = result;
    state.filteredData = result.data;

    // Aggiorna date picker con i valori reali del dataset
    if (!dateFrom && result.dateRange.min) document.getElementById('date-from').value = result.dateRange.min;
    if (!dateTo   && result.dateRange.max) document.getElementById('date-to').value   = result.dateRange.max;

    updateStats(result);
    setBadge('loaded', `${result.filtered} chiamate`);

    document.getElementById('stats-section').style.display   = '';
    document.getElementById('analyze-section').style.display = '';

  } catch (e) {
    alert('Errore caricamento: ' + e.message);
    setBadge('error', 'Errore');
  } finally {
    document.getElementById('load-data').textContent = '⏳ Carica dati';
    document.getElementById('load-data').disabled = false;
  }
}

function updateStats(result) {
  document.getElementById('stat-total').textContent    = result.total;
  document.getElementById('stat-filtered').textContent = result.filtered;

  const dates = new Set(result.data.map(r => r._date).filter(Boolean));
  document.getElementById('stat-days').textContent = dates.size;

  const catCol = result.catCol;
  if (catCol) {
    const cats = new Set(result.data.map(r => r[catCol]).filter(Boolean));
    document.getElementById('stat-cats').textContent = cats.size;
  } else {
    document.getElementById('stat-cats').textContent = '—';
  }
}

// ─── Analisi singola ──────────────────────────────────────────────────────────
async function runAnalysis(type) {
  if (!state.filteredData) {
    alert('Carica prima i dati usando il pulsante "Carica dati".');
    return;
  }
  if (state.runningAnalysis) return;

  state.runningAnalysis = true;
  setBadge('running', 'Analisi…');

  const resultEl = document.getElementById('result-' + type);
  resultEl.innerHTML = '<div class="loading-box"><div class="spinner"></div><span>Claude sta analizzando le trascrizioni…</span></div>';
  switchTab(type);

  const dateFrom = document.getElementById('date-from').value;
  const dateTo   = document.getElementById('date-to').value;

  try {
    const response = await fetch('/api/analyze', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        data: state.filteredData,
        analysisType: type,
        meta: {
          file: state.currentFile,
          dateFrom,
          dateTo,
        },
      }),
    });

    if (!response.ok) throw new Error('Errore server: ' + response.status);

    let markdown = '';
    resultEl.innerHTML = '<div class="md-content" id="md-' + type + '"></div>';
    const mdEl = document.getElementById('md-' + type);

    await readSSE(response, event => {
      if (event.type === 'chunk') {
        markdown += event.text;
        mdEl.innerHTML = marked.parse(markdown);
        resultEl.scrollTop = resultEl.scrollHeight;
      } else if (event.type === 'error') {
        mdEl.innerHTML = `<div class="error-box">❌ ${escapeHtml(event.message)}</div>`;
      }
    });

  } catch (e) {
    resultEl.innerHTML = `<div class="error-box">❌ ${escapeHtml(e.message)}</div>`;
  } finally {
    state.runningAnalysis = false;
    setBadge('loaded', `${state.filteredData.length} chiamate`);
  }
}

// ─── Analizza tutto in sequenza ───────────────────────────────────────────────
async function analyzeAll() {
  if (!state.filteredData) {
    alert('Carica prima i dati.');
    return;
  }
  const types = ['topics', 'sentiment', 'frustration', 'unresolved', 'anomalies', 'quality', 'summary'];
  const labels = {
    topics: 'Topic Ricorrenti', sentiment: 'Sentiment', frustration: 'Frustrazione',
    unresolved: 'Casi Irrisolti', anomalies: 'Anomalie', quality: 'Qualità Operatori', summary: 'Sintesi'
  };

  showProgress('Avvio analisi completa…', '0 / ' + types.length + ' completate');

  for (let i = 0; i < types.length; i++) {
    const t = types[i];
    showProgress(`Analisi: ${labels[t]}`, `${i} / ${types.length} completate`);
    switchTab(t);
    await runAnalysis(t);
    await sleep(400);
  }

  hideProgress();
}

// ─── SSE helper ───────────────────────────────────────────────────────────────
async function readSSE(response, onEvent) {
  const reader  = response.body.getReader();
  const decoder = new TextDecoder('utf-8');
  let buffer = '';

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;

    buffer += decoder.decode(value, { stream: true });
    const lines = buffer.split('\n');
    buffer = lines.pop();

    for (const line of lines) {
      if (line.startsWith('data: ')) {
        try {
          const event = JSON.parse(line.slice(6));
          onEvent(event);
        } catch (_) {}
      }
    }
  }
}

// ─── Chat ─────────────────────────────────────────────────────────────────────
function bindChat() {
  const input   = document.getElementById('chat-input');
  const sendBtn = document.getElementById('chat-send');

  sendBtn.addEventListener('click', sendChat);
  input.addEventListener('keydown', e => {
    if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); sendChat(); }
  });

  document.querySelectorAll('.suggestion-btn').forEach(btn => {
    btn.addEventListener('click', () => {
      input.value = btn.dataset.q;
      sendChat();
    });
  });
}

async function sendChat() {
  const input   = document.getElementById('chat-input');
  const sendBtn = document.getElementById('chat-send');
  const msg     = input.value.trim();
  if (!msg) return;

  input.value = '';
  sendBtn.disabled = true;

  // Aggiungi messaggio utente
  appendChatMsg('user', msg);
  state.chatHistory.push({ role: 'user', content: msg });

  // Crea bolla assistente con loading
  const assistantEl = appendChatMsg('assistant', null);
  const bubbleEl    = assistantEl.querySelector('.chat-bubble');
  bubbleEl.innerHTML = '<div class="typing-dots"><span></span><span></span><span></span></div>';

  // Contesto dati correnti
  const ctx = state.filteredData ? {
    file: state.currentFile,
    dateFrom: document.getElementById('date-from').value,
    dateTo:   document.getElementById('date-to').value,
    count: state.filteredData.length,
    categories: state.allData?.categories || [],
    data: state.filteredData,
  } : null;

  try {
    const response = await fetch('/api/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        message: msg,
        context: ctx,
        history: state.chatHistory.slice(-8),
      }),
    });

    if (!response.ok) throw new Error('Errore server: ' + response.status);

    let markdown = '';
    bubbleEl.innerHTML = '';
    expandChat();

    await readSSE(response, event => {
      if (event.type === 'chunk') {
        markdown += event.text;
        bubbleEl.innerHTML = '<div class="md-content">' + marked.parse(markdown) + '</div>';
        scrollChatToBottom();
      } else if (event.type === 'error') {
        bubbleEl.innerHTML = `<div class="error-box">❌ ${escapeHtml(event.message)}</div>`;
      }
    });

    state.chatHistory.push({ role: 'assistant', content: markdown });

  } catch (e) {
    bubbleEl.innerHTML = `<div class="error-box">❌ ${escapeHtml(e.message)}</div>`;
  } finally {
    sendBtn.disabled = false;
    input.focus();
  }
}

function appendChatMsg(role, text) {
  const msgsEl  = document.getElementById('chat-messages');
  const welcome = msgsEl.querySelector('.chat-welcome');
  if (welcome) welcome.remove();

  const msgEl = document.createElement('div');
  msgEl.className = `chat-msg ${role}`;
  msgEl.innerHTML = `
    <div class="chat-avatar">${role === 'user' ? '👤' : '✈'}</div>
    <div class="chat-bubble">${text ? escapeHtml(text) : ''}</div>`;
  msgsEl.appendChild(msgEl);
  scrollChatToBottom();
  return msgEl;
}

function scrollChatToBottom() {
  const el = document.getElementById('chat-messages');
  el.scrollTop = el.scrollHeight;
}

// ─── UI helpers ───────────────────────────────────────────────────────────────
function switchTab(type) {
  const btn = document.querySelector(`.tab-btn[data-tab="${type}"]`);
  if (btn) btn.click();
}

function setBadge(state, text) {
  const el = document.getElementById('status-badge');
  el.className = `badge badge-${state}`;
  el.textContent = text;
}

function showProgress(msg, sub) {
  document.getElementById('progress-msg').textContent = msg;
  document.getElementById('progress-sub').textContent = sub || '';
  document.getElementById('progress-overlay').style.display = 'flex';
}

function hideProgress() {
  document.getElementById('progress-overlay').style.display = 'none';
}

function escapeHtml(str) {
  return String(str)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function sleep(ms) { return new Promise(r => setTimeout(r, ms)); }
