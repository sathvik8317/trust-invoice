# CLAUDE.md — TrustInvoice

> **`no-nutrient` branch:** Nutrient DWS is gone (extraction, signing, Viewer). See `README.md` for the current
> design. Anything below about DWS, API keys, signing or the Viewer describes `main` only. The validation
> rules, decision engine, state names and coding conventions still apply.

Implementation guide and persistent project memory. Read this before writing any code.

**Source of truth, in priority order:**
1. `PRD_TrustInvoice.md` — product purpose, scope, decision logic, success criteria
2. `Technical_Requirements_TrustInvoice.md` (TRD) — architecture, verified Nutrient details, security
3. `App_Flow_TrustInvoice.md` — screens, journeys, interactions, error states

This file summarizes and records decisions. It does not replace those documents. When they conflict, see
**§15 The PRD is the authority**.

---

## 1. Project overview

TrustInvoice is an **AI trust pipeline for business documents**, built for the DevNetwork
[API + Cloud + AI] Hackathon 2026, Nutrient DWS Challenge. **Deadline: Sept 3 2026, 22:30 IST.**

The first and only workflow in this build: **messy invoice → verified invoice**. Compliance with the
France e-invoicing mandate is the dated reason to build it now, not the product's identity. Other
workflows (ID docs, appraisals, redaction review) are a one-line direction in the pitch — **never build
them**.

Optimize for a reliable end-to-end demo under 4 minutes, not production infrastructure.

## 2. Core product goal

Answer "why should I trust this document?" with two independent signals, not one:

- **Signal 1 — Confidence**, from Nutrient DWS extraction. How sure the model is it *read* the field right.
- **Signal 2 — Validation rules**, our own deterministic Python. Whether the value *makes sense*.

Confidence alone misses a perfectly-read but wrong number. Validation alone misses a misread digit that
coincidentally passes a math check. Every decision must trace to a specific rule or a specific score —
never to one tuned number nobody can defend.

**Never silently discard a document.** The system approves, asks a human, or blocks until a human looks.

## 3. Non-negotiable functional requirements

From PRD §7.1, all must ship:

1. Upload a PDF invoice
2. Extract fields via Nutrient DWS Data Extraction, each with a confidence score
3. Run the validation rules (§9 below) against extracted fields
4. Trust Decision Engine → one of three outcomes per field
5. Every flagged field carries a plain-language reason
6. Review screen shows original PDF + flagged field + reason, side by side (DWS Viewer)
7. Reviewer can **Confirm** or **Correct** a flagged field
8. Convert resolved fields into a structured e-invoice format (custom schema first)
9. Sign digitally through DWS once every Blocked and Review field is resolved
10. Audit log: what was extracted, what was flagged and why, what a human changed, when
11. Trust Check summary screen

### The three states — use these exact names everywhere

**`Auto-approved`** · **`Human review required`** · **`Blocked`**

**Banned words: "rejected", "auto-reject", "denied".** A document is never thrown away. "Blocked" means
"cannot be finalized until a human resolves it."

Reason strings are written **per rule**. No shared fallback message like "validation failed" (PRD risk #4).

## 4. Architecture and stack

```
React + Vite  <-->  FastAPI (Python)  <-->  Nutrient DWS (Extraction, Sign, Viewer)
                          |
                       SQLite (jobs, fields, validations, audit_log)
```

Backend: Python 3.11+, FastAPI, Uvicorn, Pydantic, **httpx (async)**, SQLAlchemy, SQLite.
Frontend: React, Vite, plain CSS, `@nutrient-sdk/viewer`.

**The backend is the only thing that talks to the DWS REST APIs.** The frontend never holds a Processor or
Extraction key.

## 5. Nutrient DWS integration rules

### Three credentials, three different things

| Key | Where it lives | Used for |
|---|---|---|
| `DWS_PROCESSOR_API_KEY` | backend `.env` **only** | `POST /sign` |
| `DWS_EXTRACTION_API_KEY` | backend `.env` **only** | `POST /extraction/extract` — separate product, separate tenant, **cannot** reuse the Processor key |
| `VITE_NUTRIENT_PUBLISHABLE_KEY` | frontend bundle — **client-safe by design** | Viewer |

The publishable key is a deliberately different kind of credential, not a weaker API key. It is meant to
ship to the browser.

### Extraction — ✅ CONFIRMED, use exactly this

```
POST https://api.nutrient.io/extraction/extract
Authorization: Bearer <DWS_EXTRACTION_API_KEY>
Content-Type: multipart/form-data

  file:         <PDF binary>
  instructions: <a JSON *string*, not a nested body field>
    {
      "schema":      { <standard JSON Schema: type, properties, required> },
      "parseConfig": { "mode": "agentic", "options": { "language": "auto" } },
      "options":     { "includeCitations": true, "strict": true, "multimodal": true }
    }
```

- **Stream the response to a file** (`httpx` streaming), do not `.json()` it in one shot.
- Schema is **standard JSON Schema**. A "Date" field is `{"type":"string","format":"date"}` — there is no
  native date type.
- Field keys are **`snake_case`** (see TRD §5.1.2 for the exact 13-field schema and the per-field
  description text — copy it verbatim, including the seller/buyer disambiguation instructions).
- `"agentic"` is the only verified `parseConfig.mode`. Do not use others.

### Response structure — ✅ CONFIRMED (Phase 0 spike, Aug 20, 2026)

The response body is `{"output": {"data": {...}, "metadata": {...}, "pages": [...]}, ...}`.

- **`output.data.<field>`** holds the actual extracted value. Values are **not** at `output.<field>`.
- **`output.metadata.<field>`** holds that field's confidence, bbox, source_bboxes,
  confidenceComponents, match, pageIndex, pageNumber.
- **`output.metadata.line_items` is an array**, one entry per line item, each entry keyed by sub-field
  name (`description`, `quantity`, `unit_price`, `line_total`) holding the same full per-field metadata
  block a top-level field gets. Array-item metadata is **not** nested inside `output.data.line_items[i]`.
- **`output.pages[]`** holds page dimensions (`width`, `height`).

This is the confirmed basis for the Phase 4 flattener in `nutrient.py`.

### Confidence — read this before touching the Decision Engine

- Read confidence from **`output.metadata.<field_name>.confidence`** and nowhere else.
- It is a **0–1 float**.
- It is a **heuristic signal assembled from components (`groundingScore`, `formatScore`,
  `recognitionScore`), with `"source": "no-logprobs"` — NOT a probability.**
  **Never render or say "95% likely correct."** `0.95` does not mean 95% chance of being right.
- **Never** use the Studio UI's "Parse: X%" badge. It is a different number. Observed on one run: Studio
  showed "Parse: 100%" while the JSON `confidence` was `0.9697`.

### Citations and bounding boxes — ✅ CONFIRMED, and core to the product

Every field carries `bbox {x,y,width,height}`, `source_bboxes[]`, and `match`. Page dimensions are at
`output.pages[].width/height`. This lets the Field Detail drawer show *"this value came from this exact
highlighted region on page 1."* That is the visual answer to the product's entire premise — **treat it as
core, not a nice-to-have.**

### Four artifacts, not two — original, resolved, signed, structured JSON

Finalization produces (or references) four distinct things, each with one job. Never conflate them:

- **Original PDF** (`Job.stored_path`, `<job_id>.pdf`) — the immutable source/audit artifact, exactly as
  uploaded. Never modified by anything, including finalization. `GET /jobs/{id}/file` always serves this.
- **Resolved PDF** (`Job.resolved_path`, `<job_id>_resolved.pdf`) — the original PDF with every field a
  reviewer actually changed the value of redacted and replaced with its effective resolved value, built
  fresh from the original on every finalize attempt (`pdf_resolve.py`). Exists only as an intermediate,
  pre-signing artifact.
- **Signed PDF** (`Job.signed_path`, `<job_id>_signed.pdf`) — the resolved PDF, cryptographically signed.
  This is what `/sign` now receives — **not** the original (see Decision 1 in §15 for why this changed).
- **Structured JSON** (`GET /jobs/{id}/invoice.json`) — already built from each field's effective value
  (`invoice_output.py`'s `_effective_value`), unchanged by this. The JSON and the signed PDF must always
  agree, since both now derive from the same effective values.

**Resolved *preview* PDF** (`GET /jobs/{id}/preview.pdf`) — the review-time counterpart of the resolved
PDF: same `_corrections_for_pdf` list, same `pdf_resolve.build_resolved_pdf` engine, but built in memory
per request and **never persisted** (not `Job.resolved_path`, never a disk file). The Field Detail Viewer
loads this instead of `/file` so it shows the effective document state after corrections, not the stale
printed one. Rebuilt from the untouched original every call (no edit stacking); with zero corrections it
returns the original bytes verbatim. Cache-busting is the frontend's job — `FieldDetailDrawer`'s
`previewVersion()` appends a deterministic `?v=<correction-set>` token so the Viewer refetches iff a
correction changed. On a `PdfResolveError` the endpoint falls back to the original rather than erroring
the review screen. This is a transient review artifact, not a source artifact — do not conflate it with
the four above.

**Viewer reload on a correction (`PdfViewer.jsx`) — the SDK constraints that dictate the design.**
`@nutrient-sdk/viewer` 1.17: a second `NutrientViewer.load()` on a container already in use is rejected
outright, and `NutrientViewer.unload()` tears the **shared** WASM worker down asynchronously with **no
completion signal**. Every attempt to `unload()` a superseded/closed viewer broke something: inline →
the next `load()` renders a permanent blank skeleton; deferred/timer-driven → it fires later and blanks
whatever viewer is mounted by then (fields opening for some rows, blank for others). So:
1. The container `<div>` is **keyed on `documentUrl`** — every `load()` gets a pristine node, so
   "container already in use" can't fire when the `?v=` token changes.
2. **`unload()` is never called.** When React removes a container (drawer close, or the keyed node on a
   `documentUrl` change) the SDK's own container-removal detection cleans that instance up. It logs a
   `Cannot read properties of null` from its resize observer as the node goes — noisy on the
   Finalize→Signed transition, but harmless, and far better than a viewer that silently stops rendering.

Do not reintroduce `NutrientViewer.unload()` anywhere in this component — it has been tried in every
form and each one stalls or blanks a live viewer.

**Why a resolved PDF exists at all:** a real, reported bug — the signed PDF kept showing the original
printed/extracted values even after a reviewer corrected them internally, because `/sign` was still being
called on `job.stored_path`. Fixed by inserting a redact-and-replace step between finalize's guard and the
`/sign` call.

**Which fields get edited:** only ones where `resolved_value` is present *and differs from* the raw
`value` (`routes.py`'s `_corrections_for_pdf`). A Confirmed field has `resolved_value == value` by
definition (App Flow: Confirm force-approves the value as printed, it never changes it), so it correctly
produces no PDF edit — matching "do not rewrite every field unnecessarily." An Auto-approved field a
reviewer edits (Sec 15 below covers this UX) goes through the identical `resolution_action == "correct"`
path, so it's treated exactly the same as any other correction here.

**Coordinate source — bbox/source_bboxes/page_index/output.pages\[\], the same data the direct Nutrient
Viewer highlight already uses, and the same ratio-scale technique** (DWS's bbox and a PDF page's own space
share the same top-left origin — confirmed independently for PyMuPDF too). No new coordinate source, no
invented transform.

**A real bbox-precision gap, found empirically on `sample_invoice_math_mismatch.pdf`:** `tax_amount`'s
*own* `bbox` on that real captured extraction is not a tight single-line box — it's the entire totals
block (subtotal/tax/total together, ~6% of page height vs ~1-1.3% for a normal single-line field).
Redacting at that scale would erase the surrounding, uncorrected fields too. `pdf_resolve.py` handles this
in two steps, in order: (1) search *inside* the field's own bbox region for the field's own already-known
raw value text (a couple of common numeric-formatting variants) to recover a tight target rect — real page
content, not a guess; (2) if that search finds nothing, fall back to skipping the field's PDF edit
entirely when its bbox is implausibly tall for a single value (`MAX_BBOX_HEIGHT_FRACTION_OF_PAGE = 0.05`),
rather than risk a destructive edit. Either way, `resolved_value`/JSON/decision for that field are
completely unaffected — this only concerns the field's own cosmetic PDF edit.

**Decoration lines (e.g. a strikethrough over a struck-through original value, as in
`sample_invoice_high_confidence_wrong.pdf`):** DWS's bbox is tight to the glyphs, but a strikethrough is
drawn independently and can extend further than the text it crosses out, leaving a visible remnant
otherwise. The redaction rect is widened to also cover any real drawing object sharing that exact row
(vertical center within the bbox's own range, horizontally touching it) — again real page content found
within the field's own row, not a guessed padding value.

**PDF-editing method:** PyMuPDF (`fitz`) — inspected the environment first, found nothing already
installed for this (`reportlab` is present but only used to generate the sample fixtures, never a runtime
dependency). **Two steps per page:** (1) a *text-free* `page.add_redact_annot(rect, fill=white)` +
`page.apply_redactions()` whites out the original glyphs; (2) `page.insert_text((x, baseline), new_value,
fontname=…, fontsize=…, color=…)` draws the new value. Step 2 reads the replaced value's own span
(`get_text("dict", clip=rect)`) for its exact size, colour, **weight** (the bold Total row stays bold),
and baseline, and right-aligns to where the original ended. **Do not put the replacement text inside the
redaction annotation** (`add_redact_annot(text=…)`) — PyMuPDF shrinks that text to fit the annotation
rect, so a 10pt value came out ~7.5pt, visibly smaller than the rest of the row (real reported bug).
`insert_text` honours `fontsize` exactly. `_builtin_font()` maps the source font name onto a PyMuPDF
built-in so no font file needs embedding.

**Non-destructive by construction, not by a special-cased guard:** every finalize attempt opens a *fresh*
copy of `job.stored_path` and rebuilds the resolved PDF from scratch — a correction's redact+replace can
never be applied twice, or land on top of a previous edit, because there is no "previous edit" to land on;
the original is never touched.

### Signing — two distinct, layered workflows against the same endpoint

Both hit `POST https://api.nutrient.io/sign`. "Basic signing" is the foundational request/response contract
(endpoint shape, sync behavior, error codes); "the visible signature workflow" is the request TrustInvoice
actually sends, layering placement/appearance parameters on top. They are not alternatives to pick between —
the app always uses the visible workflow — but they were verified separately and are documented separately
so it's clear which fact came from which verification.

**`file` is the resolved PDF, not the original.** This is the one input change from the two workflows'
original verification: `job.resolved_path`'s bytes go to `/sign`, never `job.stored_path`'s (see the
"Four artifacts" section above). Nothing about the signing request/response contract itself changed.

#### Basic signing — ✅ CONFIRMED (previously verified)

```
POST https://api.nutrient.io/sign
Authorization: Bearer <DWS_PROCESSOR_API_KEY>
Accept: application/pdf
Content-Type: multipart/form-data

  file: <PDF binary>
  data: <JSON string, optional signing parameters>
```

- **Synchronous.** Returns the raw signed PDF binary at 200. **No job-ID polling.**
- Cryptographic signing works. Independently verified (Aug 22-23, 2026) against a real signed PDF: the
  `/ByteRange`-covered bytes' SHA-256 digest matches the signature's embedded `messageDigest` exactly, the
  PKCS#7/RSA signature verifies against the signer certificate, and the PDF is structurally valid.
- Map errors distinctly, don't collapse to "signing failed": `400` (has a `failingPaths` array — use it for
  a precise message), `401`, `402`, `408`, `413`, `422`, `500`.
- **This basic-signing request did not contain `signatureType` or `cadesLevel`.** At the time (Aug 19,
  2026), the live API Explorer for this bare-bones request didn't surface either parameter, so the project
  correctly treated them as unverified for signing generally. That finding was scoped to this basic
  request — see below for why it doesn't apply to the visible-signature workflow.

#### Visible signature workflow — ✅ CONFIRMED (Aug 25, 2026, Nutrient Solutions Engineer guidance)

```
POST https://api.nutrient.io/sign
Authorization: Bearer <DWS_PROCESSOR_API_KEY>
Accept: application/pdf
Content-Type: multipart/form-data

  file: <PDF binary>
  data: {"signatureType": "cades",
         "cadesLevel": "b-lt",
         "flatten": true,
         "position": {"pageIndex": 0, "rect": [340, 40, 220, 90]},
         "appearance": {"mode": "signatureAndDescription", "contentType": "image/png",
                        "showSigner": true, "showReason": true, "showLocation": true,
                        "showSignDate": true, "showWatermark": true},
         "signatureMetadata": {"signerName": "TrustInvoice",
                                "signatureReason": "Document verified by TrustInvoice",
                                "signatureLocation": "Automated verification"}}
```

This `data` block is **verbatim guidance from a Nutrient Solutions Engineer (Aug 25, 2026)**, confirming
that `signatureType`/`cadesLevel` **are** part of this endpoint's schema — specifically for this
placement/appearance (CAdES) signing path, which the earlier basic-signing verification never exercised.
This is the request TrustInvoice's `/sign` call actually sends (`nutrient.py`'s `SIGN_DATA`).

**Confirmed by live testing against the real endpoint (Aug 25, 2026):**
- **`position.rect` produces a real, non-zero-area signature.** Requesting `rect: [340, 40, 220, 90]`
  (`[left, bottom, width, height]` in PDF points) on `position.pageIndex: 0` came back as PDF
  `/Rect [340 711.89 560 801.89]` on an A4 page (595 × 842 pt) — width `560-340=220`, height
  `801.89-711.89=90`, matching the request exactly. Nutrient measures `bottom` as an offset **down from
  the top of the page**, not up from the bottom (`842 - 40 - 90 = 711.89` — confirmed from the real
  output, not documented elsewhere, worth remembering if a different placement is ever needed).
- Cryptographic signing still holds with this request: `openssl smime -verify` passes, `openssl cms
  -verify -binary` passes (the non-`-binary` form fails on CRLF canonicalization of detached binary
  content — a known `openssl cms` quirk, not a signature problem), and `pdfinfo` confirms a structurally
  valid single-page PDF.
- `appearance.mode: "signatureAndDescription"` renders the signer/reason/location/date text supplied by
  `signatureMetadata`, controlled by `showSigner`/`showReason`/`showLocation`/`showSignDate`, alongside
  `showWatermark`.
- An `image` multipart part is available (per Nutrient) for an embedded graphic but is **not used** —
  the SE's verified sample doesn't include one. Do not add one speculatively.

**`position.rect` `[340, 40, 220, 90]` and `pageIndex: 0` are the SE's own tested example — do not alter
them speculatively** (e.g. to adapt to page size or a different corner) without new verified guidance. Do
not invent other `cadesLevel` values.

### Viewer — ✅ CONFIRMED, closed end to end via the Phase 0 spike (Aug 20, 2026)

```js
import NutrientViewer from '@nutrient-sdk/viewer';   // v1.17.0

NutrientViewer.load({
  container,
  session: import.meta.env.VITE_NUTRIENT_PUBLISHABLE_KEY,   // `session`, NOT `publishableKey`
  document: pdfUrl,                                          // URL | File | ArrayBuffer all work
  useCDN: true,                                               // required under a Vite dev bundle
});
```

**The auth option is `session`, not `publishableKey`.** TRD §5.3 is corrected to match.

**`useCDN: true` is required in a Vite dev build.** Without it (or an explicit `baseUrl`), the SDK's
asset-path auto-detection fails inside Vite's dependency-bundled module graph and throws
`TypeError: Cannot read properties of null (reading 'src')` on load. Confirmed via a real app-served PDF
in a real browser (zero console errors, full toolbar, page content rendered).

**Phase 9 implementation constraint, found during the spike:** `NutrientViewer.load()` is async and the
SDK synchronously marks a container "in use" as soon as `.load()` starts — a second `.load()` call on the
same container before the first settles is rejected (`Configuration#container is already used...`). The
real `PdfViewer` component must **guard against concurrent `.load()` calls on one container**, and must
only call `NutrientViewer.unload()` after a `.load()` call has actually resolved — never on a container
whose load is still pending. (React 18 StrictMode's dev-only double effect-invoke is what surfaces this;
the guard is needed regardless, since it's about the SDK's own contract, not a StrictMode-only issue.)

Use the publishable-key flow. The `POST /tokens` JWT flow works but is **not** the approach here.

### Package choice

Use **raw `httpx`** against the REST endpoints. Do **not** depend on the `nutrient-dws` PyPI package —
whether it supports schema-guided extraction is ⚠️ UNVERIFIED and whether it supports signing is 🔲 TO
VERIFY. Nutrient's own dashboard code generator emits raw HTTP calls for extraction.

## 6. Backend / frontend responsibilities

| Nutrient DWS does | We build |
|---|---|
| Reads the PDF, extracts fields with confidence scores | The validation rule engine (math + format checks) |
| Renders the document for review (Viewer) | The Trust Decision Engine (confidence + validation) |
| Digitally signs the final document | Reason codes, Trust Check UI, audit log |

- **Backend owns:** all DWS calls, all persistence, all decisions. It is the only source of truth for a
  field's state.
- **Frontend owns:** screen state and overlay state only. It never re-computes a decision locally — it
  renders what `GET /api/jobs/{id}` returns.

## 7. Security rules

- Processor and Extraction keys live **only** in backend `.env`. Never sent to the frontend, never
  committed. `.env` is gitignored; `.env.example` holds empty placeholders.
- CORS restricted to the frontend origin.
- Uploaded PDFs stored under a generated UUID, never the original filename.
- Validate file type and size **at upload, before any DWS call is made**.
- **Rotate any key that has ever appeared in a chat, screenshot, doc, or commit.** Nutrient's dashboard
  "View Code" output embeds your real live key automatically — never paste it anywhere without swapping in
  a placeholder first.

## 8. Scope boundaries and explicit non-goals

**Do not build, even though the API exists or it seems useful:**

Classify · PDF Accessibility API · the `/tokens` JWT flow as primary Viewer auth · batch processing ·
multi-user auth, login, or permissions · History screen · a second workflow · non-English invoices ·
Docker, CI, Redis/Celery, Alembic, or production hosting · a state management library · an ORM repository
or service layer.

**EN 16931 / Factur-X output is a final polish step only** (PRD §10). Custom JSON schema first. A working
trust pipeline with a simple output format is a complete product; a half-working pipeline with a perfect
standards-compliant document is not.

Do not expand scope merely because an optional Nutrient feature exists.

## 9. Validation rules and the Decision Engine

### Rules — every rule is guarded and returns `passed` | `failed` | `skipped`

**A rule runs only when all of its operands are present and numeric. Otherwise it returns `skipped`, never
`failed`.** Without this guard, a missing extraction manufactures a false `Blocked`. **Absent data is not
evidence of error.** Missing *required business* fields are `required_fields_present`'s job and nothing
else's. `skipped` rules taint no fields, and appear in the audit trail so the skip is visible, not silent.

| `rule_id` | Logic | Runs only when | Severity |
|---|---|---|---|
| `line_items_sum_subtotal` | `sum(line_total) == subtotal` ± tol | `subtotal` present, `line_items` non-empty, every item has numeric `line_total` | hard |
| `line_item_math` | `quantity * unit_price == line_total` ± tol | that item has all three numeric | hard |
| `tax_math` | `subtotal * tax_rate == tax_amount` ± tol | all three present and numeric | hard |
| `total_math` | `subtotal + tax_amount == total` ± tol | all three present and numeric | hard |
| `tax_id_format` | matches pattern for the stated country | field present and non-empty | **hard** |
| `required_fields_present` | invoice number, date, seller, buyer, total non-empty | always | **soft** |
| `date_sane` | real date, not in the future | `invoice_date` present and parseable | **soft** |

Money is compared as `Decimal` against `config.MONEY_TOLERANCE` (default `0.01`). **Never float `==`.**

**`tax_rate` normalization (confirmed via Phase 0, e.g. a printed "20%" extracts as `20`, not `0.20`):**
`tax_math` normalizes `tax_rate` to a fraction (`raw / 100`) before computing `subtotal * tax_rate`. The
**raw extracted value is never overwritten** — see Decision 7 in §15.

### Decision Engine

```
for each field:
    # only outcome == "failed" counts. "skipped" taints nothing.
    hard_fail = any failed HARD rule touching this field
    soft_fail = any failed SOFT rule touching this field
    low_conf  = confidence is not None and confidence < CONFIDENCE_THRESHOLD
    missing   = not present

    if hard_fail                          -> Blocked
    elif soft_fail or low_conf or missing -> Human review required
    else                                  -> Auto-approved
```

**A failing rule taints every field it reads**, and each field takes the worst outcome across all rules
touching it. When `sum(line_totals) != subtotal`, both `subtotal` and every `line_items[i].line_total` are
Blocked — we genuinely don't know which number is wrong, and showing all suspects is more honest than
blaming one and pointing the reviewer at the wrong row.

`CONFIDENCE_THRESHOLD = 0.85` in `config.py`, as a **tunable heuristic cut, not a probability**. Tune it
with observed data from the sample set, never by taste.

## 10. Testing requirements

- `pytest`, in `backend/tests/`. Cover `validation.py` and `decision.py`. TDD these two — they are the
  product.
- **Fixtures are real captured extraction payloads**, saved verbatim. Never hand-write a fake DWS response.
- **Mandatory gate — the high-confidence-wrong case (TRD §13).** Observed for real: a struck-through
  `$5,400` line item was extracted at **0.95 confidence** while the document's own subtotal only
  reconciles with the corrected `$1,850`. The engine is **not complete** until a test proves
  `line_items_sum_subtotal` routes that field to **Blocked regardless of the confidence score**.
- **Mandatory — missing-operand cases.** An invoice with no line items, and one missing `tax_rate`, must
  produce `skipped` and **must not** land in Blocked.

## 11. Build / run commands

_Filled in at the end of Phase 1._

```
# backend
cd backend && uvicorn app.main:app --reload     # http://localhost:8000
cd backend && pytest

# frontend
cd frontend && npm run dev                       # http://localhost:5173, proxies /api
```

## 12. Implementation constraints from the source documents

- **PRD §10 build priority:** get `upload → extract → validate → decide → review → resolve → sign → audit`
  rock solid end to end, even with an ugly UI, *before* any standards work.
- **Finalize & Sign is `disabled` until every Review and Blocked field is resolved.** Prevent the click —
  do not let it fire and show an error (App Flow §7).
- **Correct re-runs validation** for that field on save. If it still fails, it stays flagged. **Confirm**
  force-resolves (the human overrode a too-strict rule) and needs no extra confirmation step, just a toast.
- **One overlay level deep.** The Field Detail drawer and the Finalize modal never stack. The Correct input
  appears inline inside the drawer, not in a nested overlay.
- **Missing fields are shown, never dropped.** Coverage reads `N fields extracted out of M (N/M)`; missing
  fields appear in the flagged list with a reason and route to Human review required.
- **Zero fields flagged** → render no "Why?" section at all, not an empty header.
- **Errors keep you on the current screen** with a plain-language message and "Try Again" that retries the
  same step on the same file. Never force a re-upload, never show a blank screen.
- Field-count denominator is **13** (the top-level schema fields in TRD §5.1.2). The PRD's "12/12" is
  illustrative, not a spec.
- Build the 2–3 **deliberately broken sample invoices early**, not at demo time (PRD risk #1). Keep the
  struck-through-value document as a permanent fixture — it is the single clearest demo moment.

## 13. Verified Nutrient details must be followed exactly

Where the TRD records a ✅ CONFIRMED endpoint, parameter, header, response shape, or auth flow, **use that
exact detail**. Do not substitute a generic implementation, a "cleaner" parameter name, or a remembered
pattern from another SDK.

## 14. Never invent unverified API behavior

**Confidence legend:**
- ✅ **CONFIRMED** — verified against docs or a live test. Safe to implement against.
- ⚠️ **UNVERIFIED** — seen once, not tested. **Do not assume.**
- 🔲 **TO VERIFY** — no basis yet. **Verify before integration.**

**Never write integration code against a ⚠️ or 🔲 item.** Run a spike first: call the real endpoint with a
real key, capture the real request/response, then update the TRD (retag to ✅ with the date). Never invent
a Nutrient endpoint, parameter, header, auth flow, or package behavior to fill a gap.

**Current status:**

| Item | Tag |
|---|---|
| Extract endpoint, request shape, streaming response | ✅ |
| `metadata.<field>.confidence`, 0–1 heuristic float | ✅ |
| `bbox` / `source_bboxes` / `output.pages[].width,height` | ✅ |
| `/sign` endpoint, synchronous, raw binary response, error codes | ✅ |
| Visible signature placement (`signatureType`/`cadesLevel`, `position.{pageIndex,rect}`, `appearance.mode: "signatureAndDescription"`) | ✅ — verified guidance from a Nutrient Solutions Engineer, re-verified against a real signed PDF (Aug 25, 2026), see §5's Signing section |
| `@nutrient-sdk/viewer` v1.17.0, `session:` auth, URL/File/ArrayBuffer | ✅ |
| Two separate backend keys, publishable key is client-safe | ✅ |
| A real app-served invoice rendering in the Viewer | ✅ — closed Phase 0 (Aug 20, 2026); needs `session:` auth + `useCDN: true` under Vite dev |
| Where/whether `apiVersion` can be pinned in the extract request | ⚠️ — **do not invent a slot for it**; ship unpinned |
| `parseConfig.mode` values other than `"agentic"` | ⚠️ — use only `"agentic"` |
| `nutrient-dws` package: extraction support | ⚠️ — sidestepped, use `httpx` |
| `nutrient-dws` package: signing support | 🔲 — sidestepped, use `httpx` |
| Tax ID patterns beyond FR | 🔲 — start with FR + a permissive fallback |
| `output.metadata` shape for array sub-fields (`line_items[i].*`) | ✅ — confirmed Phase 0 (Aug 20, 2026), see §5's Response structure note |

## 15. The PRD is the authority

Do not change, reinterpret, or "improve" a PRD decision without explicit approval. Where the PRD is
**silent**, flag the gap rather than deciding silently. Where the PRD and a companion document
**disagree**, the PRD wins and the discrepancy gets flagged.

### Approved decisions — binding, do not re-derive or reverse

1. **What gets signed → the resolved PDF (originally the original uploaded PDF; changed, see below).**
   `/sign` takes a PDF; the structured invoice is JSON, so they cannot be one artifact. The signature
   attests *"this document passed TrustInvoice's trust check at time T, with these values."* **Revised**
   after a real reported bug: the signed PDF kept showing stale original/printed values even after a
   reviewer corrected them, because `/sign` was being called on the untouched original. Finalization now
   builds a **resolved PDF** first — the original with every reviewer-changed field's value redacted and
   replaced in place (`pdf_resolve.py`, PyMuPDF) — and signs *that*. The original PDF (`stored_path`) is
   never modified and remains the immutable source/audit artifact; the resolved PDF is a separate artifact
   built fresh on every finalize attempt. See §5's "Four artifacts" section for the full design. The
   audit trail still records every correction's before/after regardless. **No PDF-*generation* dependency**
   (an invoice is never built from scratch, e.g. with ReportLab) — PyMuPDF only edits the existing document
   in place, a materially different and much smaller kind of dependency than full PDF generation.
2. **Signature appearance → visible, with signer/reason/location/date** (the visible signature workflow's
   `data` block in §5). The decision to sign at all remains approved and unchanged — chosen over Nutrient's
   invisible default for demo legibility. The app sends the **visible signature workflow** request
   (`signatureType`, `cadesLevel`, `flatten: true`, `position.{pageIndex,rect}`,
   `appearance.mode: "signatureAndDescription"`, `signatureMetadata`) — verified guidance from a Nutrient
   Solutions Engineer, Aug 25, 2026, and confirmed by live testing against a real signed PDF (non-zero
   `/Rect`, valid signature). §5 also separately documents basic signing (endpoint shape, sync behavior,
   error codes) as its own, earlier verification — see §5 for why the two are documented apart. Use the
   SE's visible-workflow request verbatim; do not alter `position.rect`/`pageIndex` speculatively.
3. **Endpoint shape → consolidated.** `POST /api/upload` runs extract → validate → decide as one background
   task; the frontend polls a single `GET /api/jobs/{id}`. PRD §11.2's separate `/extract`, `/validate`,
   `/decide` endpoints are **not** built — App Flow §6 has no user interaction between those steps.
   *This is the one knowing departure from the PRD, and it is approved.*
4. **Cross-field rule attribution → a failing rule taints every field it reads** (see §9).
5. **`required_fields_present` → soft.** ⚠️ *Implementation decision on a point the PRD does not classify.*
   PRD §4.2's hard examples are "math doesn't add up" and "invalid ID format"; App Flow §7 explicitly routes
   missing fields to Human review required. Soft is also the only internally consistent choice, since
   `present == false` already routes to Review — hard would have one rule Block what another sends to
   Review. A missing value is something a human can supply; it is not a contradiction the way broken
   arithmetic is.
6. **`date_sane` → soft.** ⚠️ *Implementation decision on a point the PRD does not classify.* A bad date is
   worth human eyes but is a plausibility signal, not a provable internal contradiction, so it does not meet
   the bar the PRD sets for its hard-rule examples.
7. **`tax_rate` → preserve raw, normalize only for calculation.** ⚠️ *Implementation decision, confirmed
   necessary by a real Phase 0 extraction (Aug 20, 2026): a printed "20%" extracts as `20`, not `0.20`.*
   The `fields` row stores the raw extracted value exactly as DWS returned it (`20`), for auditability —
   it is never overwritten. `tax_math` divides by 100 internally before comparing, and any UI display of
   the raw value must not silently reinterpret it as a fraction.

**Decisions 5, 6, and 7 are implementation decisions, not readings of the PRD.** The PRD is silent on all
three. Treat them as settled choices changeable only by explicit approval — do not re-derive them, and do
not "correct" them back on the assumption they were inferred.

Corrected against the PRD: **`tax_id_format` is hard**, per PRD §4.2's "invalid ID format" hard-rule
example. An early draft had it soft.

## 16. Coding conventions

- `snake_case` field keys throughout, backend and frontend.
- `Decimal` for money, compared against a named tolerance constant. Never float equality.
- One file per concern. `nutrient.py` is the **only** file that talks to DWS. `pdf_resolve.py` is the
  **only** file that edits PDF content (the resolved-PDF step, via PyMuPDF) — it has no DB knowledge;
  `routes.py` builds its `Correction` list from `Field` rows.
- Line items are stored as `fields` rows with dotted names (`line_items[0].line_total`) so one uniform
  decision and resolution path covers every field. No second table, no polymorphism.
- Per-rule reason strings, written individually. No shared fallback.
- **No speculative abstractions**: no interface with one implementation, no factory for one product, no
  config for a value that never changes. Shortest working code wins. Delete over add.
- Mark deliberate corner-cuts with a `# ponytail:` comment naming the ceiling and the upgrade path.
