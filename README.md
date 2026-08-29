# TrustInvoice

An AI trust pipeline for business documents. First workflow: messy invoice → verified invoice.
Combines Nutrient DWS extraction confidence with an independent, deterministic validation rule engine
to route each field to **Auto-approved**, **Human review required**, or **Blocked** — never silently
discarded. Built for the DevNetwork [API + Cloud + AI] Hackathon 2026, Nutrient DWS Challenge.

See [`CLAUDE.md`](CLAUDE.md) for the full implementation guide, [`PRD_TrustInvoice.md`](PRD_TrustInvoice.md)
for product scope, [`Technical_Requirements_TrustInvoice.md`](Technical_Requirements_TrustInvoice.md) for
verified Nutrient DWS integration details, and [`App_Flow_TrustInvoice.md`](App_Flow_TrustInvoice.md) for
screens and journeys.

## Status

The end-to-end trust pipeline is complete and demoable: upload → extract (Nutrient DWS) → validate →
Trust Decision Engine → human review (Confirm / Correct) → resolved PDF → digital signature → audit trail,
with the Nutrient Viewer embedded in the review screen. Backend test suite: 224 passing (`cd backend &&
pytest`).

## Live demo

See [`DEPLOYMENT.md`](DEPLOYMENT.md) for hosting the frontend on Vercel and the backend on Render. Local
development is unchanged and needs no deployment config.

## Setup

### Backend

```
cd backend
python -m venv venv
venv\Scripts\python.exe -m pip install -r requirements.txt
copy .env.example .env    # then fill in DWS_PROCESSOR_API_KEY and DWS_EXTRACTION_API_KEY
```

### Frontend

```
cd frontend
npm install
copy .env.example .env    # then fill in VITE_NUTRIENT_PUBLISHABLE_KEY
```

## Run

```
# backend — http://localhost:8000
cd backend
venv\Scripts\python.exe -m uvicorn app.main:app --reload

# frontend — http://localhost:5173, proxies /api and /health to the backend
cd frontend
npm run dev
```

## Test

```
cd backend
venv\Scripts\python.exe -m pytest
```

## Credentials

Three separate keys, three separate purposes — see `CLAUDE.md` Sec 5:

| Key | Lives in | Used for |
|---|---|---|
| `DWS_PROCESSOR_API_KEY` | `backend/.env` | Signing |
| `DWS_EXTRACTION_API_KEY` | `backend/.env` | Extraction |
| `VITE_NUTRIENT_PUBLISHABLE_KEY` | `frontend/.env` | Viewer (client-safe by design) |

Never commit `.env` files. Rotate any key that has appeared in chat, a screenshot, or a commit.
