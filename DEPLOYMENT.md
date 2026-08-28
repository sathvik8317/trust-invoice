# Deploying TrustInvoice (live demo)

This is **deployment support only** — no product logic changes. Local
development is unaffected: with no env vars set, the frontend still uses
relative paths and Vite's dev proxy (`npm run dev` + `uvicorn app.main:app`).

```
                    ┌─────────────────────┐
                    │       Vercel        │
                    │   React / Vite UI   │
                    └──────────┬──────────┘
                               │  HTTPS  (VITE_API_BASE_URL)
                               ▼
                    ┌─────────────────────┐
                    │       Render        │
                    │     FastAPI API     │
                    │  SQLite + storage/  │   (ephemeral on free tier)
                    └──────────┬──────────┘
                               │
                               ▼
                    ┌─────────────────────┐
                    │    Nutrient DWS     │
                    │ Extraction + Sign   │
                    └─────────────────────┘
```

Deploy the **backend first** (you need its URL for the frontend), then the
frontend, then point the backend's CORS at the frontend.

---

## 1. Backend → Render

1. Render dashboard → **New → Blueprint** → select this repo. Render reads
   [`backend/render.yaml`](backend/render.yaml) and creates a free web
   service running:

   ```
   uvicorn app.main:app --host 0.0.0.0 --port $PORT
   ```

2. Set these environment variables in the Render dashboard
   (`render.yaml` marks them `sync: false` so Render prompts for them —
   **the real values are never in git**):

   | Variable | Value | Notes |
   |---|---|---|
   | `DWS_PROCESSOR_API_KEY` | *(your DWS Processor key)* | `POST /sign` only. Server-side. |
   | `DWS_EXTRACTION_API_KEY` | *(your DWS Data Extraction key)* | Separate product/tenant. Server-side. |
   | `FRONTEND_ORIGIN` | *(only if your frontend URL differs from the one below)* | Adds another allowed CORS origin. `https://trust-invoice-six.vercel.app` is already pinned in `main.py`. |

   Optional (defaults live in `backend/app/config.py`):
   `EXTRACTION_TIMEOUT_SECONDS` (blueprint sets `240`),
   `SIGN_TIMEOUT_SECONDS`, `CONFIDENCE_THRESHOLD`, `MONEY_TOLERANCE`,
   `MAX_UPLOAD_SIZE_MB`, `DATABASE_URL`.

3. Deploy. Health check: `GET https://<service>.onrender.com/health` →
   `{"status":"ok"}`. Note the service URL.

**Free-tier caveats:** the instance sleeps after ~15 min idle and
cold-starts (~50 s) on the next request; the filesystem is ephemeral, so
the SQLite DB and `storage/` (uploaded / resolved / signed PDFs) reset on
every deploy. Fine for a single demo run (upload → review → sign);
add a paid disk if you need persistence across deploys.

---

## 2. Frontend → Vercel

1. Vercel dashboard → **Add New → Project** → this repo →
   **Root Directory: `frontend`**. Vercel auto-detects Vite
   (`npm run build`, output `dist`).

2. Set environment variables (Vite inlines these at **build time**, so set
   them before the first deploy):

   | Variable | Value |
   |---|---|
   | `VITE_NUTRIENT_PUBLISHABLE_KEY` | *(your Nutrient Viewer **publishable** key — client-safe by design)* |
   | `VITE_API_BASE_URL` | `https://<service>.onrender.com` (from step 1, no trailing slash) |

3. Deploy. The production URL `https://trust-invoice-six.vercel.app` is
   already allowed by the backend's CORS config. If your project deploys
   under a different URL, set `FRONTEND_ORIGIN` to it on Render (that adds
   it to the allowed origins) and redeploy.

---

## Security

- **Only** `VITE_`-prefixed vars reach the browser. The Nutrient **publishable**
  key is meant to ship client-side; the DWS **Processor** and **Extraction**
  keys are secrets and live **only** on Render.
- `.env` files are git-ignored. `.env.example` files hold empty placeholders.
- A public demo URL makes **real, metered** DWS calls (~24 credits/invoice)
  and real signing requests on every use — consider taking the link down
  after judging.

## Verify (no browser automation needed)

```bash
# backend up
curl -s https://<service>.onrender.com/health

# CORS allows the frontend
curl -s -I -H "Origin: https://<vercel-url>" https://<service>.onrender.com/health \
  | grep -i access-control-allow-origin

# frontend was built against the right backend
curl -s https://<vercel-url>/ | grep -o 'assets/index-[^"]*\.js'
```

Then open the Vercel URL, upload `samples/sample_invoice_math_mismatch.pdf`,
and confirm the Trust Check screen appears after extraction.
