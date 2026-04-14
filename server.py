"""
AeroBlu VoC Dashboard — Python/Flask backend
Richiede: pip install flask pandas openpyxl anthropic
"""

import os
import re
import json
from datetime import datetime
import anthropic
from flask import Flask, request, jsonify, Response, send_from_directory

app = Flask(__name__, static_folder='public', static_url_path='')

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
TRASCRIZIONI_DIR = os.path.join(BASE_DIR, 'trascrizioni')

os.makedirs(TRASCRIZIONI_DIR, exist_ok=True)

# ─── Utility: parsing date ────────────────────────────────────────────────────

def parse_date(value):
    if not value:
        return None
    s = str(value).strip()
    # DD/MM/YYYY o DD-MM-YYYY o DD.MM.YYYY
    m = re.match(r'^(\d{1,2})[/\-\.](\d{1,2})[/\-\.](\d{4})$', s)
    if m:
        try:
            return datetime(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        except:
            return None
    # ISO e altri formati
    for fmt in ('%Y-%m-%d', '%Y/%m/%d', '%d-%m-%Y', '%d/%m/%Y'):
        try:
            return datetime.strptime(s[:10], fmt)
        except:
            pass
    return None

def to_iso_date(value):
    d = parse_date(value)
    if not d:
        return ''
    return d.strftime('%Y-%m-%d')

# ─── Utility: carica file xlsx/csv ───────────────────────────────────────────

def load_file(filename):
    import pandas as pd

    # Cerca prima in trascrizioni/, poi nella root
    for base in [TRASCRIZIONI_DIR, BASE_DIR]:
        path = os.path.join(base, filename)
        if os.path.exists(path):
            if filename.lower().endswith('.csv'):
                df = pd.read_csv(path, dtype=str)
            else:
                df = pd.read_excel(path, dtype=str)
            df = df.fillna('')
            return df.to_dict(orient='records')

    raise FileNotFoundError(f'File non trovato: {filename}')

# ─── API: upload file ────────────────────────────────────────────────────────

@app.post('/api/upload')
def api_upload():
    if 'file' not in request.files:
        return jsonify({'error': 'Nessun file ricevuto'}), 400
    f = request.files['file']
    if not f.filename:
        return jsonify({'error': 'Nome file vuoto'}), 400
    ext = os.path.splitext(f.filename)[1].lower()
    if ext not in ('.xlsx', '.xls', '.csv'):
        return jsonify({'error': 'Formato non supportato. Usa XLSX o CSV.'}), 400
    dest = os.path.join(TRASCRIZIONI_DIR, f.filename)
    f.save(dest)
    return jsonify({'ok': True, 'name': f.filename})

# ─── API: lista file disponibili ─────────────────────────────────────────────

@app.get('/api/files')
def api_files():
    pattern = re.compile(r'\.(csv|xlsx|xls)$', re.IGNORECASE)
    result = []
    seen = set()

    if os.path.exists(TRASCRIZIONI_DIR):
        for f in os.listdir(TRASCRIZIONI_DIR):
            if pattern.search(f):
                result.append({'name': f, 'location': 'trascrizioni'})
                seen.add(f)

    for f in os.listdir(BASE_DIR):
        if pattern.search(f) and f not in seen:
            result.append({'name': f, 'location': 'root'})

    return jsonify(result)

# ─── API: carica dati con filtro data ────────────────────────────────────────

@app.get('/api/data')
def api_data():
    filename = request.args.get('file')
    date_from = request.args.get('dateFrom', '')
    date_to = request.args.get('dateTo', '')

    if not filename:
        return jsonify({'error': 'File non specificato'}), 400

    try:
        raw = load_file(filename)
        if not raw:
            return jsonify({'total': 0, 'filtered': 0, 'data': [], 'columns': [], 'dates': []})

        columns = list(raw[0].keys())

        # Auto-rilevamento colonne
        date_col   = next((c for c in columns if re.search(r'data|date', c, re.I)), columns[min(1, len(columns)-1)])
        transc_col = next((c for c in columns if re.search(r'trascrizione|transcript', c, re.I)), columns[-1])
        cat_col    = next((c for c in columns if re.search(r'categor|ticket', c, re.I)), None)
        dur_col    = next((c for c in columns if re.search(r'durata|duration', c, re.I)), None)

        # Normalizza date
        data = []
        for row in raw:
            r = dict(row)
            r['_date']      = to_iso_date(row.get(date_col, ''))
            r['_dateCol']   = date_col
            r['_transcCol'] = transc_col
            r['_catCol']    = cat_col
            r['_durCol']    = dur_col
            data.append(r)

        filtered = data
        if date_from:
            filtered = [r for r in filtered if r['_date'] and r['_date'] >= date_from]
        if date_to:
            filtered = [r for r in filtered if r['_date'] and r['_date'] <= date_to]

        dates = sorted(set(r['_date'] for r in data if r['_date']))
        categories = list(set(r[cat_col] for r in data if cat_col and r.get(cat_col))) if cat_col else []

        return jsonify({
            'total': len(data),
            'filtered': len(filtered),
            'data': filtered,
            'columns': columns,
            'dateCol': date_col,
            'transcCol': transc_col,
            'catCol': cat_col,
            'durCol': dur_col,
            'dates': dates,
            'categories': categories,
            'dateRange': {'min': dates[0] if dates else '', 'max': dates[-1] if dates else ''}
        })

    except Exception as e:
        print(f'Errore caricamento dati: {e}')
        return jsonify({'error': str(e)}), 500

# ─── Anthropic API helper ─────────────────────────────────────────────────────

def call_claude_stream(prompt):
    """Chiama Claude API con streaming reale e restituisce i token uno per uno."""
    try:
        client = anthropic.Anthropic(api_key=os.environ.get('ANTHROPIC_API_KEY'))
        with client.messages.stream(
            model='claude-sonnet-4-6',
            max_tokens=4096,
            messages=[{'role': 'user', 'content': prompt}],
        ) as stream:
            for text in stream.text_stream:
                yield text
    except anthropic.AuthenticationError:
        yield '[ERRORE: API key Anthropic non valida o mancante. Imposta la variabile ANTHROPIC_API_KEY.]'
    except Exception as e:
        yield f'[ERRORE: {e}]'

# ─── Formatta trascrizioni per il prompt ─────────────────────────────────────

def format_transcripts(data, max_chars=None):
    if not data:
        return 'Nessuna trascrizione disponibile.'

    n = len(data)
    if max_chars is None:
        if n > 100:   max_chars = 280
        elif n > 50:  max_chars = 480
        elif n > 20:  max_chars = 800
        else:         max_chars = 1400

    parts = []
    for i, row in enumerate(data):
        id_val = row.get('ID Chiamata') or row.get(list(row.keys())[0]) or str(i + 1)
        date   = row.get('_date', '')
        cat    = row.get(row['_catCol'], '') if row.get('_catCol') else ''
        dur    = row.get(row['_durCol'], '') if row.get('_durCol') else ''
        text   = row.get(row['_transcCol'], '') if row.get('_transcCol') else ''
        body   = text[:max_chars] + ' […]' if len(text) > max_chars else text

        header = f'--- #{id_val} | {date}'
        if cat: header += f' | {cat}'
        if dur: header += f' | {dur} min'
        header += ' ---'
        parts.append(f'{header}\n{body}')

    return '\n\n'.join(parts)

# ─── Prompt builder ───────────────────────────────────────────────────────────

def build_prompt(analysis_type, data, meta):
    n = len(data)
    # Per "unresolved" limita a 100 trascrizioni con testo corto
    if analysis_type == 'unresolved' and len(data) > 100:
        import random
        sample_data = random.sample(data, 100)
        ctx = format_transcripts(sample_data, 200)
        n = 100
    else:
        ctx = format_transcripts(data, 180 if analysis_type == 'unresolved' else None)
    date_from = meta.get('dateFrom', 'N/D')
    date_to   = meta.get('dateTo', 'N/D')

    header = (
        f'Sei un analista senior di Customer Experience per **AeroBlu**, compagnia aerea italiana.\n'
        f'Periodo: {date_from} → {date_to} | Chiamate analizzate: {n}\n\n'
    )

    prompts = {

        'topics': header + f'''## ANALISI: TOPIC RICORRENTI

Analizza le {n} trascrizioni seguenti e individua i **10 topic/problemi più frequenti**.

Per ogni topic fornisci:
1. **Nome** e breve descrizione
2. **N° occorrenze** e **%** sul totale
3. 2 esempi concreti citati brevemente dalla trascrizione
4. **Urgenza**: 🔴 Alta / 🟡 Media / 🟢 Bassa
5. Una raccomandazione operativa concreta

Poi aggiungi:
### Distribuzione per Macro-categoria
Raggruppa i topic in macro-aree (es. bagaglio, voli, rimborsi, check-in, ecc.) con percentuali.

### Raccomandazioni Prioritarie
3–5 azioni per ridurre il volume di chiamate sui topic più frequenti.

---
TRASCRIZIONI:
{ctx}''',

        'sentiment': header + f'''## ANALISI: SENTIMENT DEI CLIENTI

Analizza lo stato emotivo e il sentiment in queste {n} trascrizioni.

### Distribuzione Sentiment
Classifica ogni chiamata in: Molto Positivo / Positivo / Neutro / Negativo / Molto Negativo.
Mostra percentuali e un esempio per categoria.

### Driver Principali
- Top 5 cause di sentiment **negativo** (con citazioni brevi)
- Top 5 cause di sentiment **positivo** (con citazioni brevi)

### Dinamica Durante la Chiamata
- Quante chiamate peggiorano (escalation emotiva)?
- Quante migliorano grazie all'operatore (de-escalation)?

### Clienti a Rischio Abbandono
Profili emersi con alta probabilità di churn.

### NPS Stimato
Fornisci una stima del Net Promoter Score con motivazione.

---
TRASCRIZIONI:
{ctx}''',

        'frustration': header + f'''## ANALISI: FRUSTRAZIONE — OPERATORE vs AZIENDA

Per ogni chiamata con frustrazione evidente, identifica dove è diretta:
- 🧑‍💼 **Verso l'Operatore** (lentezza, scarsa competenza, mancanza empatia, errori)
- 🏢 **Verso l'Azienda/Procedure** (policy rigide, disservizi, rimborsi negati, sistemi tecnici)
- ⚡ **Verso Entrambi**
- ✅ **Nessuna frustrazione evidente**

### Riepilogo Quantitativo
Percentuali per categoria con esempi citati.

### I 5 Casi Più Critici
Descrivi brevemente le 5 chiamate con frustrazione più intensa.

### Pattern Ricorrenti
- Quali situazioni aziendali generano più frustrazione?
- Quali comportamenti degli operatori scatenano frustrazione?

### Raccomandazioni
Azioni specifiche per azienda e per operatori.

---
TRASCRIZIONI:
{ctx}''',

        'unresolved': header + f'''## ANALISI: CASI IRRISOLTI CON PRIORITÀ

Identifica le chiamate in cui il problema **non è stato risolto** entro la telefonata.

### Lista Casi Irrisolti
Per ogni caso:
| ID | Problema | Causa mancata risoluzione | Priorità | Azione Suggerita |
|---|---|---|---|---|

**Criteri priorità:**
- 🔴 **Alta**: cliente molto frustrato, urgenza (volo imminente, bagaglio perso, salute, rimborso elevato)
- 🟡 **Media**: modifica prenotazione, reclamo formale, voucher pendente
- 🟢 **Bassa**: info non fornita, richiesta estetica

### Statistiche
- N° casi irrisolti e % sul totale
- Categorie con più irrisolti

### Raccomandazioni FCR
Come migliorare il tasso di risoluzione al primo contatto (First Call Resolution).

---
TRASCRIZIONI:
{ctx}''',

        'anomalies': header + f'''## ANALISI: ANOMALIE E SEGNALI D'ALLERTA

Analizza le {n} trascrizioni e identifica elementi insoliti, picchi anomali o segnali preoccupanti.

### Anomalie Rilevate
Elenca anomalie specifiche:
- Picchi di una categoria di problema
- Disservizi sistemici (stesso problema da più clienti)
- Menzioni di problemi tecnici (app, sito, check-in online)
- Richieste insolite di escalation o supervisore
- Comportamenti anomali degli operatori
- Tematiche inusuali per un call center aereo

### Segnali d'Allerta 🚨
Problemi che potrebbero esplodere se non gestiti entro 24–48h.

### Pattern Insoliti
Cosa non rientra nella "normalità operativa" di un call center aereo?

### Azioni Urgenti
Lista concreta ordinata per urgenza con responsabile suggerito.

---
TRASCRIZIONI:
{ctx}''',

        'quality': header + f'''## ANALISI: QUALITÀ DEGLI OPERATORI

Valuta la performance degli operatori del call center AeroBlu su queste {n} chiamate.

### Metriche Aggregate (stimate)
- Tasso di risoluzione al primo contatto
- Livello di empatia medio (1–5)
- Accuratezza delle informazioni fornite
- Aderenza alle procedure
- Professionalità e tono

### Best Practice Rilevate
Comportamenti virtuosi da valorizzare e replicare nel team.

### Aree di Miglioramento
- Lacune di competenza ricorrenti
- Errori comunicativi frequenti
- Situazioni gestite male

### Profili Operatore
Descrivi 3 archetipi emersi dall'analisi (eccellente, nella media, da formare).

### Piano di Formazione Suggerito
5 moduli formativi prioritari, con obiettivo e formato suggerito.

---
TRASCRIZIONI:
{ctx}''',

        'summary': header + f'''## SINTESI ESECUTIVA PER IL MANAGEMENT — AeroBlu

Prepara una sintesi **concisa e actionable** per il Direttore Customer Experience di AeroBlu.

### 📊 KPI del Periodo
Tabella con: volume chiamate, sentiment medio, FCR stimato, categorie più critiche, durata media.

### 🚨 Problemi Critici (Intervento Entro 48h)
Max 3 problemi urgenti con impatto stimato sul cliente e sul business.

### 📈 Trend Emergenti
Tendenze positive e negative rispetto ai pattern tipici.

### 💡 Top 5 Opportunità di Miglioramento
Iniziative con maggiore impatto su soddisfazione cliente e riduzione costi operativi.

### 👥 Valutazione Team
Sintesi della performance operatori con semaforo (🟢/🟡/🔴) per area.

### 🎯 Raccomandazioni Strategiche
3 iniziative a medio-lungo termine (3–6 mesi) per migliorare la CX di AeroBlu.

### 📋 Action Plan
| Azione | Priorità | Owner Suggerito | Timeline |
|---|---|---|---|
Almeno 8 action items concreti.

---
TRASCRIZIONI:
{ctx}''',
    }

    return prompts.get(analysis_type, f'{header}Analizza queste trascrizioni AeroBlu e fornisci insights utili:\n\n{ctx}')

# ─── API: analisi (SSE streaming) ────────────────────────────────────────────

@app.post('/api/analyze')
def api_analyze():
    body = request.get_json()
    data          = body.get('data', [])
    analysis_type = body.get('analysisType', '')
    meta          = body.get('meta', {})

    if not data or not analysis_type:
        return jsonify({'error': 'Parametri mancanti'}), 400

    def generate():
        try:
            prompt = build_prompt(analysis_type, data, meta)
            chunks = call_claude_stream(prompt)
            for chunk in chunks:
                try:
                    yield f'data: {json.dumps({"type": "chunk", "text": chunk})}\n\n'
                except (BrokenPipeError, GeneratorExit):
                    return
            yield f'data: {json.dumps({"type": "done"})}\n\n'
        except Exception as e:
            yield f'data: {json.dumps({"type": "error", "message": str(e)})}\n\n'

    return Response(generate(), mimetype='text/event-stream',
                    headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'})

# ─── API: chat libera (SSE streaming) ────────────────────────────────────────

@app.post('/api/chat')
def api_chat():
    body    = request.get_json()
    message = body.get('message', '')
    context = body.get('context', None)
    history = body.get('history', [])

    if not message:
        return jsonify({'error': 'Messaggio vuoto'}), 400

    def generate():
        try:
            ctx_block = ''
            if context and context.get('count', 0) > 0:
                all_data = context.get('data') or []
                cats     = ', '.join(context.get('categories', [])) or 'N/D'
                ctx_block = (
                    f'DATI CARICATI:\n'
                    f'File: {context.get("file")} | Periodo: {context.get("dateFrom", "N/D")} – {context.get("dateTo", "N/D")} | Chiamate: {context.get("count")}\n'
                    f'Categorie: {cats}\n\n'
                    f'TRASCRIZIONI ({len(all_data)} chiamate):\n'
                    f'{format_transcripts(all_data)}\n\n'
                )

            hist_str = '\n\n'.join(
                f'{"Utente" if h["role"] == "user" else "Assistente"}: {h["content"]}'
                for h in (history or [])[-6:]
            )

            prompt = (
                'Sei un assistente esperto di Customer Experience per AeroBlu, compagnia aerea italiana.\n'
                'Hai accesso ai dati delle trascrizioni del call center. Rispondi in italiano, in modo professionale e conciso.\n'
                'Usa markdown per formattare le risposte quando utile.\n\n'
                + ctx_block
                + (f'CONVERSAZIONE PRECEDENTE:\n{hist_str}\n\n' if hist_str else '')
                + f'Utente: {message}\n\nAssistente:'
            )

            chunks = call_claude_stream(prompt)
            for chunk in chunks:
                try:
                    yield f'data: {json.dumps({"type": "chunk", "text": chunk})}\n\n'
                except (BrokenPipeError, GeneratorExit):
                    return
            yield f'data: {json.dumps({"type": "done"})}\n\n'

        except Exception as e:
            yield f'data: {json.dumps({"type": "error", "message": str(e)})}\n\n'

    return Response(generate(), mimetype='text/event-stream',
                    headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'})

# ─── Serve frontend ───────────────────────────────────────────────────────────

@app.get('/')
def index():
    return send_from_directory('public', 'index.html')

# ─── Avvio ───────────────────────────────────────────────────────────────────

if __name__ == '__main__':
    print('\n✈  AeroBlu VoC Dashboard (Python)')
    print('   → http://localhost:3000')
    print(f'\n   Cartella dati: trascrizioni/')
    print(f'   Metti il file XLSX in: trascrizioni/\n')
    app.run(host='0.0.0.0', port=3000, debug=False, threaded=True)
