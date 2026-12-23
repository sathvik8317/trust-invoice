# TrustInvoice

An AI trust pipeline for invoices. It reads a PDF invoice, checks it with a deterministic rule
engine, and routes each field to **Auto-approved**, **Human review required**, or **Blocked**. Nothing is
silently discarded. Everything runs on your own machine.

It started as an entry for the DevNetwork [API + Cloud + AI] Hackathon 2026 (Nutrient DWS Challenge);
that version is on the `main` branch. This branch replaces the hosted APIs with local tools:

| Job | Now |
|---|---|
| Reading the invoice | PyMuPDF (words and positions) + a local Ollama model |
| Confidence | Is the value printed word for word in the PDF? If not, a person checks it |
| Showing the document | Page image rendered by the backend, with a box over the field |
| Final document | The original PDF with your corrections applied, plus an audit trail (no digital signature) |
| Duplicates | Same file, or same seller and invoice number, goes to human review |

**Limits:** PDFs need a text layer (scanned invoices are not supported yet), and the amounts and dates are
expected as printed on the sample invoices (ISO dates).

## Setup

Install [Ollama](https://ollama.com), then:

```
ollama pull qwen2.5:3b

cd backend
python -m venv venv
venv\Scripts\python.exe -m pip install -r requirements.txt

cd ../frontend
npm install
```

`backend/.env.example` lists the optional settings (`OLLAMA_URL`, `OLLAMA_MODEL`).

## Run

```
# backend: http://localhost:8000
cd backend
venv\Scripts\python.exe -m uvicorn app.main:app --reload

# frontend: http://localhost:5173, proxies /api and /health to the backend
cd frontend
npm run dev
```

A database created by the `main` branch has a different schema: delete `backend/trustinvoice.db` first.

## Test

```
cd backend
venv\Scripts\python.exe -m pytest
```

The tests fake the model, so they run without Ollama. Sample invoices are in [`samples/`](samples/).
