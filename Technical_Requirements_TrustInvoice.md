# Technical Requirements: TrustInvoice
### Tech Stack, Tools, and APIs
### DevNetwork [API + Cloud + AI] Hackathon 2026 — Nutrient DWS Challenge

**Companion document to:** PRD_TrustInvoice.md, App_Flow_TrustInvoice.md
**Status:** Draft v8, Data Extraction and the Viewer are fully confirmed via live testing (August 19-20,
2026). Digital Signing's cryptographic signature is independently confirmed valid (August 22-23, 2026);
visible signature placement/appearance is now also confirmed (August 25, 2026) via verified guidance from a
Nutrient Solutions Engineer — see section 5.2. `/sign`'s input changed from the original uploaded PDF to a
resolved PDF (corrections applied first) — see section 5.2.3.

---

## 0. How to Read This Document (read this first)

Every Nutrient-specific claim below is tagged with one of three labels:

- **✅ CONFIRMED** — Verified directly against official Nutrient documentation, the GitHub repos for Nutrient's own tools, the PyPI package page, or a real, live dashboard/API test performed for this project.
- **⚠️ UNVERIFIED** — Seen in a doc snippet, example, or a single page, but not checked against a full current reference and not tested against a real account. This is a reasonable starting guess, not a known fact.
- **🔲 TO VERIFY** — Not found anywhere during research. Has no basis yet beyond a placeholder. Must be confirmed via the live Nutrient dashboard, current docs, or an actual test API call before it's used in code.

**Rule for implementation (including Claude Code):** Anything marked ⚠️ or 🔲 must go through a verification spike before it's built against, meaning: call the real endpoint with a real key, capture the real request/response, and only then treat it as ground truth. Do not write integration code directly against an ⚠️ or 🔲 value on the assumption that it's correct because it's written down here. Once verified, update this document: change the tag to ✅ CONFIRMED and add the date it was checked.

**Update log:**
- Aug 19, 2026: Data Extraction API (section 5.1) moved from mostly-unverified to substantially confirmed, via live testing in the Nutrient dashboard's Extract studio on three real sample documents. Details in section 5.1.
- Aug 19, 2026: Digital Signing (`/sign`, section 5.2) moved from unverified to substantially confirmed, via the Processor API's live API Explorer. Endpoint, request/response shape, and error codes are now known; the earlier `signatureType`/`cadesLevel` guess turned out not to apply to this endpoint and has been removed rather than left unresolved.
- Aug 19, 2026: Fixed an inconsistency in section 8, an unresolved `DWS_VIEWER_JWT_SECRET` placeholder was left in the env var list after section 5.3 had already confirmed the Viewer JWT is minted via `POST /tokens`, not self-signed. Removed the placeholder and replaced it with `DWS_TOKEN_API_KEY`, whose relationship to the Processor key is still ⚠️ UNVERIFIED (see section 8 and 12).
- Aug 19, 2026: Viewer (section 5.3) confirmed working via a real Vite + TypeScript test: `@nutrient-sdk/viewer` v1.17.0, client-safe publishable key, `NutrientViewer.load()`, URL/File/ArrayBuffer document loading. This is simpler than the original JWT-first design, the publishable key is now the primary approach and `DWS_TOKEN_API_KEY` has been removed from the core env config accordingly (see section 8). The `/tokens` JWT flow remains a confirmed, working, but now optional, advanced alternative (section 14).
- Aug 20, 2026: Viewer (section 5.3) closed out via the TrustInvoice Phase 0 spike, a real invoice PDF served by an actual FastAPI endpoint, loaded through `NutrientViewer.load()` in a real Vite + React dev server, verified in a real browser. Two corrections came out of it: the auth option is `session`, not `publishableKey` as the earlier snippet showed; and `useCDN: true` is required (or an explicit `baseUrl`) under a Vite dev bundle, otherwise `load()` throws on asset-path auto-detection. Section 5.3's snippet and status are updated accordingly. This was the project's last open Viewer verification item.
- Aug 22-23, 2026: Corrected an inaccurate claim in section 5.2. The signing request's explicit `appearance` block (`showWatermark: true`, `showSignDate: true`) was described as producing a visible signature. Independent, read-only verification of an actual signed PDF produced by this exact request (`openssl smime -verify` / `openssl cms -verify`, plus direct byte-level parsing of `/ByteRange` and `/Contents`) found the returned signature widget has `/Rect [0 0 0 0]` — a zero-area rectangle, confirmed from the real file, not a viewer/UI observation — so the signature is not currently visible on the page. Cryptographic signing itself is unaffected and independently confirmed valid: the `/ByteRange`-covered bytes' SHA-256 digest matches the signature's embedded `messageDigest` exactly, the PKCS#7/RSA signature verifies against the signer certificate, and the PDF is structurally valid. See sections 5.2, 11, and 12.
- Aug 25, 2026: Section 5.2 split into two documented workflows against the same endpoint: 5.2.1 basic signing (verified Aug 19-23, 2026) and 5.2.2 the visible signature workflow (new). A Nutrient Solutions Engineer supplied verified guidance for the visible-signature parameters — `signatureType: "cades"`, `cadesLevel: "b-lt"`, `flatten: true`, `position.{pageIndex,rect}`, `appearance.mode: "signatureAndDescription"` (5.2.1's basic request used `"signatureOnly"`), and `signatureMetadata` — resolving 5.2.1's zero-area `/Rect [0 0 0 0]` problem. `signatureType`/`cadesLevel` are confirmed part of this endpoint's schema for this placement/appearance path; 5.2.1's "not part of this endpoint's schema" finding was correct for the basic request it was scoped to and doesn't carry over. Re-verified end to end against a real signed PDF produced by the visible-workflow request: the returned `/Rect` is `[340, 711.89, 560, 801.89]` on an A4 page (non-zero, width/height match the requested `[340, 40, 220, 90]` exactly), `openssl smime -verify` and `openssl cms -verify -binary` both pass, and `pdfinfo` confirms a structurally valid PDF. See section 5.2.
- Aug 25, 2026 (later): Added section 5.2.3 -- a new pre-signing "resolved PDF" step, fixing a real reported bug where the signed PDF kept showing stale original/printed values after a reviewer corrected them internally. `/sign`'s `file` input (5.2.1/5.2.2) is now the resolved PDF, never the original -- the signing request/response contract itself is unchanged. New runtime dependency: PyMuPDF (`fitz`), for targeted redact-and-replace edits to the existing document (not PDF generation). See section 5.2.3 for the coordinate-mapping approach (reuses the Viewer highlight's bbox data and ratio-scale technique) and two real, empirically-found edge cases it handles: a field whose own bbox is coarser than a single line (`sample_invoice_math_mismatch.pdf`'s `tax_amount`), and a decoration line (strikethrough) extending past the text it crosses out (`sample_invoice_high_confidence_wrong.pdf`).

A consolidated checklist of every remaining ⚠️ and 🔲 item is in section 12.

---

## 1. Two Separate DWS Products (✅ CONFIRMED)

Nutrient DWS is not one single API key. There are separate products, confirmed directly from Nutrient's own GitHub repo for their MCP server integration:

> "Data Extraction is a separate product with its own tenant, so the Processor key ... cannot be reused. Set NUTRIENT_DWS_EXTRACTION_API_KEY to a Data Extraction key from the dashboard."

- **DWS Processor API** — general document engine: conversion, OCR, watermarking, **digital signing**. Its own API key. ✅ CONFIRMED
- **DWS Data Extraction API** — separate product, separate tenant, separate key, used for pulling structured fields out of a document. ✅ CONFIRMED
- **DWS Viewer API** — used for the browser-based review screen, its own JWT-based session auth, separate again from the two REST keys above. ✅ CONFIRMED that JWT-based auth is used.
- **DWS PDF Accessibility API** — a fourth product also granted under the hackathon credit pool. Not relevant to TrustInvoice's flow, noted for completeness only (see section 14).

**Hackathon credit grant: ✅ CONFIRMED.** The event's credit grant dashboard shows a very large (functionally unlimited for hackathon purposes) shared credit pool covering all four products: Processor API, Data Extraction API, PDF Accessibility API, and Viewer API. Confirmed via direct dashboard screenshots on Aug 19, 2026. This resolves the previously open question of whether hackathon credits cover more than one product, they do.

**Action for day 1 (done):** Both the Processor and Data Extraction API keys have been generated from the dashboard.

**⚠️ Security note:** A live extraction API key was pasted into this conversation as part of a dashboard-generated code sample (the dashboard auto-inserts the real key into copy-paste examples). Treat any key that has appeared in chat, a screenshot, or a doc as compromised, rotate it from the dashboard's API keys page before using it in real code or committing anything to git. This applies generally, not just to this one key: dashboard-generated example code is convenient but not safe to copy-paste into a real project without swapping in a freshly rotated key first.

---

## 2. High-Level Architecture

Our own design, not a Nutrient claim, no confidence tag needed.

```
┌─────────────┐      ┌──────────────────┐      ┌─────────────────────┐
│   React     │ <--> │  FastAPI Backend  │ <--> │  Nutrient DWS APIs   │
│  Frontend   │      │   (Python)        │      │  (Extraction, Sign,  │
└─────────────┘      └──────────────────┘      │   Viewer)            │
                              │                  └─────────────────────┘
                              v
                      ┌──────────────┐
                      │   SQLite     │
                      │  (fields,    │
                      │  validation, │
                      │  audit log)  │
                      └──────────────┘
```

The backend is the only thing that talks to DWS directly. The frontend never holds a DWS API key.

---

## 3. Backend

| Item | Choice | Tag |
|---|---|---|
| Language | Python 3.11+ | Not a Nutrient claim |
| Web framework | FastAPI | Not a Nutrient claim |
| Server | Uvicorn | Not a Nutrient claim |
| Validation / schemas | Pydantic | Not a Nutrient claim |
| HTTP client | httpx (async) | Not a Nutrient claim |
| Database | SQLite | Not a Nutrient claim |

### 3.1 Talking to DWS: package vs. raw HTTP calls

An official Python package, `nutrient-dws`, exists on PyPI. ✅ CONFIRMED to exist and to accept both keys separately (`NutrientClient(api_key=..., extract_api_key=...)`).

What is **still not confirmed**: whether this package supports schema-guided field extraction or signing, since neither is explicitly listed in its published feature set.

**New evidence (Aug 19, 2026):** the Nutrient dashboard's own "View Code" generator produces a **raw `requests` call**, not a call through the `nutrient-dws` package, to perform schema-guided extraction. This is a strong signal that Nutrient itself treats direct REST calls as the primary integration path for this feature, reinforcing the earlier recommendation.

**Recommendation (unchanged, now reinforced):** Use raw `httpx` calls (async, for consistency with FastAPI) directly against the confirmed DWS REST endpoints for extraction and signing. Do not depend on the `nutrient-dws` package for either operation unless it's separately confirmed to support them.

### 3.2 Backend dependencies (requirements.txt starting point)

```
fastapi
uvicorn[standard]
httpx
pydantic
python-dotenv
sqlalchemy
python-multipart
```

`nutrient-dws` intentionally left off this list until section 3.1's open questions are resolved in a spike.

---

## 4. Frontend

| Item | Choice | Tag |
|---|---|---|
| Framework | React | Not a Nutrient claim |
| Build tool | Vite | Not a Nutrient claim |
| Styling | Tailwind CSS or plain CSS | Not a Nutrient claim |
| PDF viewing | Nutrient Web SDK | ✅ CONFIRMED |
| npm package name | `@nutrient-sdk/viewer` | ✅ CONFIRMED (Aug 19, 2026), verified via a real Vite + TypeScript setup |
| SDK version tested | 1.17.0 | ✅ CONFIRMED, matches the Processor API's own reported version |

**Confirmed working setup:** a Vite + TypeScript project with `@nutrient-sdk/viewer` installed renders the basic Viewer successfully in the browser. Full details, including the load pattern and auth approach, are in section 5.3.

### 4.1 Frontend dependencies (package.json starting point)

```
react
react-dom
vite
axios
@nutrient-sdk/viewer
```

`@nutrient-sdk/viewer` is now confirmed and included directly, no longer held back pending verification.

---


## 5. Nutrient DWS APIs Used

### 5.1 Data Extraction API — ✅ SUBSTANTIALLY CONFIRMED

**Verified live on Aug 19, 2026** via the Nutrient dashboard's Extract studio, tested on three real sample documents (a telecom invoice, a deliberately corrupted emergency-department billing worksheet, and a construction submittal form). Both the visual schema builder and the "View Code" generated request/response were inspected directly.

**Confirmed capabilities:**

- ✅ You define fields, types (String, Number, Date, Array, Object, nested), optional/required status, and a natural-language description per field.
- ✅ Global, schema-wide natural-language instructions are supported (a separate "Instructions" box, e.g. "treat all dates as ISO 8601").
- ✅ Citations are supported (`includeCitations: true`), returning per-field source location.
- ✅ Strict schema is supported (`strict: true`), provider-enforced JSON schema output, confirming this is an LLM-backed extraction with structured output guarantees, not simple OCR + regex.
- ✅ Multimodal extraction is supported (`multimodal: true`), sending page images to the model alongside parsed text.
- ✅ Confidence is returned **per field**, as part of `output.metadata.<field_name>`.
- ✅ Confidence is a **0–1 float** (not a percentage, not the same as the Studio UI's separate "Parse: X%" badge, see section 5.1.1 below).
- ✅ `confidenceComponents` exist as a nested breakdown of the confidence score (see section 5.1.1).
- ✅ `bbox` and `source_bboxes` exist, giving pixel-coordinate bounding boxes for exactly where on the page each field's value was read from (see section 5.1.3).
- ✅ Nested arrays and objects are fully supported, including per-item, per-sub-field confidence, bbox, and citation metadata (confirmed via a `charges` array field with `code`/`description`/`fees`/`status` sub-properties, each carrying its own full metadata block).

**Confirmed endpoint and request shape:**

```
POST https://api.nutrient.io/extraction/extract
Authorization: Bearer <your_extraction_api_key>
Content-Type: multipart/form-data

  file: <the PDF binary>
  instructions: <a JSON string, NOT a nested JSON body field, containing:>
    {
      "schema": { <standard JSON Schema: type, properties, required> },
      "parseConfig": { "mode": "agentic", "options": { "language": "auto" } },
      "options": { "includeCitations": true, "strict": true, "multimodal": true }
    }
```

Notable specifics:
- The schema is **standard JSON Schema**. The Studio's "Date" field type compiles down to `{"type": "string", "format": "date"}`, there is no distinct native date type in the underlying schema.
- `parseConfig.mode` accepts at least `"agentic"` (confirmed working); other modes referenced elsewhere in Nutrient's docs (`text`, `structure`, `understand`) are ⚠️ UNVERIFIED for this specific endpoint, agentic is the only one directly tested.
- The response should be streamed to a file (`stream=True` in the confirmed sample), not loaded with a single `.json()` call, this matters more as documents get larger or `multimodal: true` sends full page images back and forth.
- Every response echoes a `configuration` block (`apiVersion`, `engine.requestedEngineVersion`, `mode`) — worth pinning `apiVersion` explicitly in requests for reproducibility across the hackathon, rather than relying on whatever "stable" resolves to on a given day.
- Credit cost per document observed: 6 credits for the extract step + 18 credits for the parse step = 24 credits total per document tested. At the hackathon's granted credit level this is a non-issue, but useful to know if estimating cost for a post-hackathon deployment.

**Auth:** Separate extraction API key, `Authorization: Bearer` header. ✅ CONFIRMED.

**Response structure — ✅ CONFIRMED (Aug 20, 2026, via the TrustInvoice Phase 0 spike):**

The response body is `{ "output": { "data": {...}, "metadata": {...}, "pages": [...] }, ... }`.

- **`output.data.<field>`** holds the actual extracted value (e.g. `output.data.total`). Values are **not**
  at `output.<field>` directly.
- **`output.metadata.<field>`** holds that field's confidence, bbox, source_bboxes, confidenceComponents,
  match, pageIndex, pageNumber — see 5.1.1 and 5.1.3 below.
- **`output.metadata.line_items` is an array**, one entry per line item, each entry keyed by sub-field name
  (`description`, `quantity`, `unit_price`, `line_total`), each holding the same full per-field metadata
  block a top-level field gets. Array-item metadata lives in this parallel `output.metadata.line_items`
  array, not nested inside `output.data.line_items[i]`.
- **`output.pages[]`** holds page dimensions (`width`, `height`), unchanged from the original design
  (section 5.1.3).

This resolves the previously open question of how array sub-field metadata is shaped, and is the confirmed
basis for the Phase 4 flattener (`app/nutrient.py`'s response parsing).

#### 5.1.1 The Confidence Model (✅ CONFIRMED, and important)

The `confidence` value is not a single opaque number, it is built from named components, confirmed directly from real response payloads:

```
confidence (0–1 float)
 ├─ groundingScore     — how precisely the value's location was pinpointed on the page
 ├─ formatScore        — only present on typed fields (Date, Number); whether the value matches the expected format
 └─ recognitionScore   — visual/OCR recognition clarity; not present on every field
```

Every field observed also carries `"source": "no-logprobs"`, meaning the confidence is a **heuristic signal assembled from these components, not a value derived from the underlying model's own token log-probabilities**.

**This has a direct, important consequence for the Trust Decision Engine, and it should be stated plainly in the product logic and anywhere confidence is explained to a judge:**

> The returned confidence is a heuristic confidence signal, not a true probability. TrustInvoice must never treat `0.95` as "95% probability of correctness."

**Implementation rule:** Use `output.metadata.<field>.confidence` as the actual decision input for the Trust Decision Engine. **Do not use the Studio UI's "Parse: X%" indicator** for anything, it is a different, separate number. Confirmed directly: on the same test run, the `total` field displayed "Parse: 100%" in the Studio's Fields view, while its real `confidence` value in the JSON response was `0.9696927825876808`. These are not interchangeable, and code should only ever read the JSON field.

#### 5.1.2 TrustInvoice Extraction Schema (confirmed structure, machine-friendly keys)

Nutrient's own example preset used field names containing spaces (`"invoice number"`, `"due date"`). The API accepts this without complaint, spaces in keys are a schema design choice, not an API constraint. TrustInvoice should use `snake_case` keys throughout instead, for clean downstream Python/JS handling:

| Field | Type | Required | Description / instructions to send the model |
|---|---|---|---|
| `invoice_number` | string | required | The unique invoice number or identifier. |
| `invoice_date` | string (date) | required | The date the invoice was issued. |
| `due_date` | string (date) | optional | The date payment is due for the invoice. |
| `seller` | string | required | The company issuing/sending the invoice. Do not select the recipient/buyer even if both company names appear prominently on the page. |
| `buyer` | string | required | The company receiving/being billed for the invoice. Do not select the sender/seller even if both company names appear prominently on the page. |
| `seller_tax_id` | string | optional | The seller's tax identification number, exactly as printed. |
| `buyer_tax_id` | string | optional | The buyer's tax identification number, exactly as printed. |
| `line_items` | array of object | optional | Each individual line item billed on the invoice. |
| `line_items[].description` | string | required (within item) | What the line item is for. |
| `line_items[].quantity` | number | optional | Quantity billed for this line item. |
| `line_items[].unit_price` | number | optional | Price per unit for this line item. |
| `line_items[].line_total` | number | optional | The line item's total as printed on the invoice (quantity × unit_price). |
| `subtotal` | number | optional | Sum of all line item totals before tax. |
| `tax_rate` | number | optional | The tax rate applied, as printed. |
| `tax_amount` | number | optional | The tax amount charged. |
| `total` | number | required | The final total amount due, including tax. |
| `currency` | string | required | Currency code for all monetary fields on this invoice, e.g. USD or EUR. |

The `seller`/`buyer` description pattern above directly follows a pattern Nutrient uses in their own sample preset (their `vendor` field explicitly instructs the model which company names to never pick, to avoid confusing sender and receiver). Applying the same explicit disambiguation to both `seller` and `buyer` is worth doing from the start, this is exactly the kind of instruction that prevents a common, otherwise-silent extraction mistake.

#### 5.1.3 Citations and Bounding Boxes (✅ CONFIRMED, and a real product opportunity)

Every extracted field carries, in addition to its value and confidence:

```
"bbox": { "x": ..., "y": ..., "width": ..., "height": ... },   // pixel coordinates on the page
"source_bboxes": [ { "bbox": {...}, "block_id": "...", "pageIndex": 0, "pageNumber": 1 }, ... ],
"match": "id_match" | "id_match_multiblock"    // whether the value came from one block or was stitched together
```

Page dimensions are included at the top level (`output.pages[].width/height`), so a bounding box can be scaled and drawn directly onto a rendered page image or into the DWS Viewer.

**This means TrustInvoice can literally show, per field:**
> "The value `FR93XXXXXXXX` came from this exact highlighted region on page 1."

This is a meaningfully stronger version of the Field Detail drawer already designed in the App Flow document (section 4). Instead of just text (Extracted / Confidence / Validation / Reason), the drawer can render the actual source region highlighted on the page, using `bbox` and the page dimensions. This should be treated as a real, buildable feature for the demo, not just a nice-to-have, it's a direct, visual answer to "why should I trust this field," which is the entire premise of the product.

### 5.2 Processor API — Digital Signing — ✅ FULLY CONFIRMED (Aug 25, 2026)

Two layered workflows against the same endpoint, verified separately and documented separately below:
**5.2.1 Basic signing** (endpoint shape, sync behavior, error codes — verified Aug 19-23, 2026) and
**5.2.2 the visible signature workflow** (placement/appearance parameters layered on top — verified Aug 25,
2026). TrustInvoice's `/sign` call always sends the visible-workflow request; basic signing is documented
in its own right because it was verified first and independently, and because its "no `signatureType`/
`cadesLevel`" finding was scoped to it specifically — see 5.2.2 for why that finding doesn't carry over.

#### 5.2.1 Basic signing — ✅ CONFIRMED (Aug 19-23, 2026)

**Verified directly from the live API Explorer (Aug 19, 2026).**

```
POST https://api.nutrient.io/sign
Authorization: Bearer <your_processor_api_key>
Accept: application/pdf
Content-Type: multipart/form-data

  file:         <the PDF binary>                          (required)
  data:         <a JSON string, optional>                 (optional signing parameters)
  image:        <binary, optional>                        (watermark image for the signature appearance)
  graphicImage: <binary, optional>                         (graphic image for the signature appearance)

Optional header:
  pspdfkit-pdf-password: <plain text, or base64:<encoded> if the input PDF is password-protected>
```

If `data` is omitted entirely, Nutrient's own docs state the defaults are `flatten: false` and an
**invisible** signature (no visible appearance at all).

**✅ CONFIRMED: this endpoint is synchronous, not async.** No job-ID polling is involved. The response
(status 200) is the **raw signed PDF binary itself**, not JSON:

```
Content-Type: application/pdf
Content-Disposition: attachment; filename="signed.pdf"
```

Two informational headers are also returned: `x-pspdfkit-request-cost` (credits used) and `x-pspdfkit-remaining-credits`.

**Confirmed error responses** (worth mapping directly to TrustInvoice's own error states, see App Flow section 7):

| Code | Meaning | Notes |
|---|---|---|
| 400 | Malformed request | Body includes a `failingPaths` array with the exact JSON path and reason, e.g. missing required property, use this for precise error messages rather than a generic "signing failed" |
| 401 | Unauthorized | No or invalid API key |
| 402 | Subscription document limit exceeded | Shouldn't apply under the hackathon's granted credit pool, but worth a distinct error message if it ever fires |
| 408 | Request timed out | |
| 413 | Input too large | Single part or total request size exceeded |
| 422 | Output too large | The resulting signed file exceeds the max output size |
| 500 | Internal server error | Nutrient-side failure |

**Cryptographic signing confirmed (Aug 22-23, 2026):** a real signed PDF produced by this basic request
(`appearance.mode: "signatureOnly"`, no `position`) was independently verified read-only, outside the
application, using `openssl smime -verify` / `openssl cms -verify` plus direct byte-level parsing of the
PDF itself: the `/ByteRange`-covered bytes' SHA-256 digest matches the signature's embedded
`messageDigest` exactly, the PKCS#7/RSA signature verifies against the signer certificate, and the PDF is
structurally valid (`pdfinfo` parses it cleanly; `/AcroForm` with `/SigFlags 3` present). However, the
returned signature widget had **`/Rect [0 0 0 0]`** — a zero-area rectangle, independently confirmed from
the real file — so the signature was not visible on the page. The correct/supported way to specify a
non-zero placement was ⚠️ UNVERIFIED at that point; see 5.2.2.

**This basic-signing request did not contain `signatureType` or `cadesLevel`.** The live API Explorer for
this request didn't surface either parameter, so the project correctly treated them as unverified for
signing generally at the time. That finding was scoped to this basic request — it is corrected, not
reversed, by 5.2.2 below.

**General capability (✅ CONFIRMED, from broader docs):** Certificate-based digital signing, PAdES/CAdES-compliant, legally recognized under eIDAS (EU), the US ESIGN Act, and similar frameworks. Nutrient supports approval signatures (multiple allowed per document); certification signatures require contacting Nutrient support. This project only needs approval signatures, which this endpoint provides by default.

**Auth:** Processor API key, `Authorization: Bearer <key>`. ✅ CONFIRMED, tested directly against this endpoint.

#### 5.2.2 Visible signature workflow — ✅ CONFIRMED (Aug 25, 2026, Nutrient Solutions Engineer guidance)

This is the request TrustInvoice's `/sign` call actually sends (`nutrient.py`'s `SIGN_DATA`), layering
placement and appearance on top of the same basic endpoint above.

**Confirmed `data` object shape — the SE's verified sample, used verbatim:**

```json
{
  "signatureType": "cades",
  "cadesLevel": "b-lt",
  "flatten": true,
  "position": {
    "pageIndex": 0,
    "rect": [340, 40, 220, 90]
  },
  "appearance": {
    "mode": "signatureAndDescription",
    "contentType": "image/png",
    "showSigner": true,
    "showReason": true,
    "showLocation": true,
    "showSignDate": true,
    "showWatermark": true
  },
  "signatureMetadata": {
    "signerName": "TrustInvoice",
    "signatureReason": "Document verified by TrustInvoice",
    "signatureLocation": "Automated verification"
  }
}
```

`position.rect` is `[left, bottom, width, height]` in PDF points on `position.pageIndex`. An `image`
multipart part is available for an embedded graphic (not used by TrustInvoice — the SE's sample doesn't
include one).

**Confirmed by live testing against the real endpoint (Aug 25, 2026):**
- **`position.rect` produces a real, non-zero-area signature**, resolving 5.2.1's zero-area `/Rect [0 0 0 0]`
  result. Requesting `rect: [340, 40, 220, 90]` on `position.pageIndex: 0` came back as PDF
  `/Rect [340 711.89 560 801.89]` on an A4 page (595 × 842 pt) — width `560-340=220`, height
  `801.89-711.89=90`, matching the request exactly. Nutrient measures `position.rect`'s `bottom` as an
  offset **down from the top of the page**, not up from the bottom (`842 - 40 - 90 = 711.89` — confirmed
  from the real output, not documented elsewhere; worth remembering if a different placement is ever
  needed).
- Cryptographic signing still holds with this request: `openssl smime -verify` passes, `openssl cms
  -verify -binary` passes (the non-`-binary` form fails on CRLF canonicalization of detached binary
  content — a known `openssl cms` quirk, not a signature defect), and `pdfinfo` confirms a structurally
  valid PDF.
- `appearance.mode: "signatureAndDescription"` (not 5.2.1's `"signatureOnly"`) renders the
  signer/reason/location/date text supplied by `signatureMetadata`, controlled by
  `showSigner`/`showReason`/`showLocation`/`showSignDate`, alongside `showWatermark`.

**`signatureType`/`cadesLevel` are part of this endpoint's schema** for this placement/appearance (CAdES)
signing path — 5.2.1's live-API-Explorer finding didn't surface them because that request never exercised
this path, not because they don't exist. Confirmed by the SE's Aug 25, 2026 guidance and by a real
successful signed-and-placed PDF. Use them exactly as shown in the `data` object above; do not invent other
`cadesLevel` values, and do not alter `position.rect`/`pageIndex` speculatively (e.g. to adapt to page
size) without new verified guidance.

#### 5.2.3 Resolved PDF — pre-signing correction step (internal, not a Nutrient API)

Not a DWS endpoint — an internal step (`app/pdf_resolve.py`) between finalize's guard and the `/sign` call
in 5.2.2, added to fix a real reported bug: the signed PDF kept showing the original printed/extracted
values even after a reviewer corrected them internally, because `/sign` was being called on
`job.stored_path` (the untouched original) directly.

**Four artifacts, one job each:**

| Artifact | DB column | File | Role |
|---|---|---|---|
| Original PDF | `Job.stored_path` | `<job_id>.pdf` | Immutable source/audit artifact — never modified |
| Resolved PDF | `Job.resolved_path` | `<job_id>_resolved.pdf` | Original + reviewer corrections, built fresh every finalize attempt |
| Signed PDF | `Job.signed_path` | `<job_id>_signed.pdf` | The resolved PDF, cryptographically signed (5.2.2's input) |
| Structured JSON | — (derived) | `GET /jobs/{id}/invoice.json` | Already built from effective values (`invoice_output.py`) — unchanged by this |

**Which fields get edited:** only where `resolved_value` is present *and differs from* the raw `value` —
a Confirmed field has `resolved_value == value` by definition, so it correctly produces no PDF edit.

**Coordinate source:** the same `bbox`/`source_bboxes`/`page_index`/`output.pages[]` data already used for
the direct Nutrient Viewer highlight (section 5.1.3), and the same ratio-scale technique — DWS's bbox and
a PDF page's own space share the same top-left origin (confirmed independently for PyMuPDF too, via
`page.get_text("words")` on a real sample). No new coordinate source, no invented transform.

**PDF-editing library:** PyMuPDF (`fitz`) — the environment was checked first; nothing suitable was
already installed (`reportlab` is present but only ever used to generate the sample fixtures, never a
runtime dependency of the app). Two steps per page: a **text-free** `page.add_redact_annot(rect,
fill=white)` + `page.apply_redactions()` whites out the original glyphs, then `page.insert_text((x,
baseline), new_value, fontname=…, fontsize=…, color=…)` draws the new value at the replaced span's exact
size, colour, weight and baseline (right-aligned to where the original ended). The replacement text is
**not** put inside the redaction annotation (`add_redact_annot(text=…)`) — PyMuPDF shrinks annotation
text to fit the rect, producing a visibly smaller value (10pt → ~7.5pt, a real reported bug);
`insert_text` honours `fontsize` exactly. This is a targeted edit of the existing document, not a
PDF-*generation* dependency — an invoice is never built from scratch.

**A real bbox-precision gap, found empirically on `sample_invoice_math_mismatch.pdf`:** `tax_amount`'s own
`bbox` on that real captured extraction is not a tight single-line box — it's the entire totals block
(subtotal/tax/total together, ~6% of page height vs ~1-1.3% for a normal single-line field on the same
document). Redacting at that scale would erase the surrounding, uncorrected fields too, so `pdf_resolve.py`
first searches *inside* the field's own bbox region for the field's own already-known raw value text (a
couple of common numeric-formatting variants) to recover a tight target rect — real page content, not a
guess — and only if that search finds nothing does it fall back to skipping the field's PDF edit entirely
when the bbox is implausibly tall for a single value (`MAX_BBOX_HEIGHT_FRACTION_OF_PAGE = 0.05`). Either
way, the field's `resolved_value`/JSON/decision are unaffected — only its cosmetic PDF edit is.

**Decoration lines** (e.g. the strikethrough over a struck-through original value, as in
`sample_invoice_high_confidence_wrong.pdf`): DWS's bbox is tight to the glyphs, but a strikethrough is
drawn independently and can extend further than the text it crosses out. The redaction rect is widened to
also cover any real drawing object sharing that exact row (vertical center within the bbox's own range,
horizontally touching it) — real page content found within the field's own row, not a guessed padding
value.

**Non-destructive by construction:** every finalize attempt opens a *fresh* copy of `job.stored_path` and
rebuilds the resolved PDF from scratch — a correction's redact+replace can never be applied twice, or land
on top of a previous edit, because the original is never touched and there is no "previous edit" to layer
onto.

### 5.3 Viewer API (DWS-managed / Web SDK) — ✅ FULLY CONFIRMED (Aug 20, 2026)

**Verified directly in a real Vite + TypeScript project (Aug 19, 2026).** The Viewer works, and it works more simply than the earlier JWT-first design assumed.

**Primary approach for TrustInvoice: the publishable key flow.**

- **Package:** `@nutrient-sdk/viewer`, version 1.17.0. ✅ CONFIRMED.
- **Auth:** a **publishable key**, generated from the dashboard. ✅ CONFIRMED **client-safe**, meaning it is meant to be embedded directly in frontend code and shipped to the browser, unlike the Processor and Extraction API keys, which must never leave the backend (see section 10). This is a deliberate, different kind of credential from the two REST API keys, not a lesser-secured version of them.
- **Confirmed load pattern:**

```javascript
import NutrientViewer from '@nutrient-sdk/viewer';

NutrientViewer.load({
  container: '#viewer-container',
  session: 'YOUR_PUBLISHABLE_KEY',        // `session`, NOT `publishableKey` (corrected Aug 20, 2026)
  document: <url | File | ArrayBuffer>,   // all three confirmed supported
  useCDN: true,                            // required in dev under Vite; see note below
});
```

**Corrected Aug 20, 2026, via the Phase 0 spike:** the publishable key is passed as `session`, not
`publishableKey`. The snippet above previously showed `publishableKey:`, which does not work.

**Also confirmed via the same spike:** without `baseUrl` or `useCDN: true`, the SDK's asset-path
auto-detection fails inside a Vite dev bundle (`.vite/deps/`), throwing
`TypeError: Cannot read properties of null (reading 'src')` on load. Passing `useCDN: true` (a real,
current SDK option, surfaced directly in the SDK's own runtime warning) resolves it by loading static
assets from Nutrient's CDN instead of auto-detecting a local path. Confirmed working with the real
publishable key against a real app-served PDF.

- **Document loading (✅ CONFIRMED, all three):** the `document` option accepts a **URL**, a **File** object (e.g. straight from a file input or drag-and-drop), or an **ArrayBuffer** (e.g. a PDF already held in memory after being fetched from the backend). This gives TrustInvoice flexibility on how the reviewer screen hands the uploaded invoice to the Viewer, no server-side document hosting step is required just to display it.
- **CDN alternative:** the same version (1.17.0) is confirmed available for direct `<script>` inclusion, not just via npm, useful if a quick standalone test page is ever needed outside the main Vite build.

**This changes the recommended integration path from what was designed earlier.** The original design assumed the backend would need to mint a short-lived JWT per session via `POST /tokens` before the frontend could open a document in the Viewer. That flow still exists and still works (see below), but it is no longer necessary for the core TrustInvoice review screen. The publishable key can be shipped directly in the frontend bundle and used to call `NutrientViewer.load()` right away, which is simpler and removes a backend round-trip from the review flow entirely.

**Secondary / advanced alternative: JWT via `POST /tokens`.** Still real and still works, kept as an option, not the default (see section 14):

- `POST https://api.nutrient.io/tokens`, `Authorization: Bearer <api_key>`, body specifying `allowedOperations` (e.g. `digital_signatures_api`, `document_editor_api`, `ocr_api`), `allowedOrigins`, and `expirationTime`.
- The dashboard can also generate a token manually per document via a "Copy Token" button (24-hour default expiry), useful for one-off manual testing.
- This path would matter if TrustInvoice ever needed per-session scoping tighter than what a publishable key provides (e.g. restricting a token to one specific document or a short expiry window per reviewer session), which is not a requirement for the hackathon build.

**✅ CONFIRMED, Aug 20, 2026 — closed via the Phase 0 spike.** A real invoice PDF served by a minimal FastAPI endpoint (`GET /api/spike/sample-invoice`) was loaded successfully via `NutrientViewer.load({ container, session, document, useCDN: true })` in a real Vite + React dev server, verified in a real browser via Playwright: zero console errors, full toolbar rendered (Thumbnails, Zoom, Print, Export, page 1/1), and the invoice's actual text content (invoice number, seller/buyer, line items, totals) visible inside the rendered page. This was the last open Viewer item; nothing about the publishable-key flow remains unverified.

### 5.4 What we are explicitly NOT using from DWS (for this build)

AI redaction, PDF/A archiving, format conversion (Office-to-PDF, image-to-PDF), the PDF Accessibility API, and the Classify tool all exist and were confirmed to be part of the granted credit pool. All out of scope for the core TrustInvoice build. Classify specifically is discussed as an optional enhancement in section 14, not dismissed outright.

---

## 6. Our Own Logic (Not DWS, No Confidence Tag Needed)

| Component | What it is |
|---|---|
| Validation rule engine | Functions that check math (line items sum to subtotal, tax math) and format (tax ID pattern) against extracted fields |
| Trust Decision Engine | Combines confidence + validation results into Auto-approved / Human review required / Blocked |
| Reason code generator | Maps a specific failed rule to a plain-language message |
| Audit log writer | Appends a row per action to SQLite |

This is entirely our own code. Nothing here depends on unverified Nutrient details, and its necessity is no longer theoretical, see section 13.

---

## 7. Dev Tools

| Tool | Purpose | Tag |
|---|---|---|
| Git + GitHub | Version control, public repo for submission | Not a Nutrient claim |
| `.env` + `.env.example` | Keep real keys out of the repo | Not a Nutrient claim |
| Nutrient dashboard's Studio + API Explorer | ✅ CONFIRMED to exist for both Data Extraction (Studio: Parse/Extract/Classify) and Processor API (API Explorer with live "Authorize" testing). Faster than Postman for one-off verification. | ✅ CONFIRMED |
| Nutrient's Postman collection | ✅ CONFIRMED to exist, still useful for repeatable test suites once the shape of each call is known | ✅ CONFIRMED |
| pytest | Tests for the validation rule engine | Not a Nutrient claim |
| Claude Code (Superpowers plugin) | Structured build, TDD-first fits the validation engine well | Not a Nutrient claim |

---

## 8. Environment Variables Needed

**Backend only** (`.env`, never sent to the frontend, never committed):

```
DWS_PROCESSOR_API_KEY=
DWS_EXTRACTION_API_KEY=
DATABASE_URL=sqlite:///./trustinvoice.db
```

**Frontend** (safe to embed in the built bundle):

```
VITE_NUTRIENT_PUBLISHABLE_KEY=
```

This key is deliberately different from the two above. It is Nutrient's client-safe publishable key for the Viewer (see section 5.3), meant to ship to the browser, unlike the Processor and Extraction keys, which must never leave the backend.

**`DWS_TOKEN_API_KEY` has been removed from the core configuration.** With the publishable-key flow confirmed as the primary Viewer approach (section 5.3), the backend no longer needs to mint JWTs via `POST /tokens` for the core review flow. If a future need arises for tighter per-session token scoping (see section 14's advanced alternative), reintroduce this variable then, backed by a confirmed answer to whether it's the same value as `DWS_PROCESSOR_API_KEY` or genuinely distinct, rather than carrying an unused, unverified variable in the meantime.

**Reminder:** rotate any key that has ever appeared in a screenshot, chat log, or committed file before using it for real (see section 1's security note).

---

## 9. Hosting for the Demo

Generic, not Nutrient-specific. A working local build plus a recorded demo video is enough for submission. If a public clickable link is wanted: backend on Render or Railway free tier, frontend on Vercel or Netlify free tier, SQLite file is fine at this scale.

---

## 10. Security Basics

- Both DWS API keys live only in the backend `.env`, never sent to the frontend.
- CORS restricted to your frontend's origin.
- Uploaded PDFs stored under a generated ID, not the original filename.
- Nutrient states DWS-managed documents are encrypted at rest and all traffic uses HTTPS (✅ CONFIRMED).
- **Practical lesson already learned this project:** dashboard-generated example code embeds your real, live API key automatically. Never paste dashboard "View Code" output into a shared chat, doc, or public repo without swapping in a placeholder first, and rotate immediately if it happens.

---

## 11. Verification Spike Status

| Item | Status |
|---|---|
| Data Extraction API: request/response shape, schema builder, confidence model, citations | ✅ Done (Aug 19, 2026), see section 5.1 |
| Processor API `/sign`: endpoint, request/response shape, synchronous behavior | ✅ Done (Aug 19, 2026), see section 5.2 |
| Processor API `/sign`: cryptographic signature validity (independent read-only verification) | ✅ Done (Aug 22-23, 2026), see section 5.2 |
| Processor API `/sign`: visible signature appearance/placement | ✅ Done (Aug 25, 2026), verified guidance from a Nutrient Solutions Engineer, re-tested against a real signed PDF (non-zero `/Rect`), see section 5.2 |
| Viewer: package name, publishable-key auth, `NutrientViewer.load()` pattern, document loading via URL/File/ArrayBuffer, Vite + TypeScript setup | ✅ Done (Aug 19, 2026), see section 5.3 |
| Viewer: loading an actual TrustInvoice invoice through a real FastAPI-served endpoint, in a real browser | ✅ Done (Aug 20, 2026, Phase 0 spike), see section 5.3 |

`/extract` and `/finalize` backend code, and the Viewer frontend integration, can now be written directly against confirmed specs — nothing about the Viewer flow remains unverified. The backend-driven JWT flow (`/tokens`) is confirmed to exist and to work, but is no longer treated as a required step, see section 5.3 and section 14.

---

## 12. Consolidated Checklist: Everything Not Yet Confirmed

| Item | Section | Tag |
|---|---|---|
| Whether `nutrient-dws` Python package supports schema-guided extraction | 3.1 | ⚠️ UNVERIFIED (leaning "use raw HTTP instead," see 3.1) |
| Whether `nutrient-dws` Python package supports signing at all | 3.1 | 🔲 TO VERIFY |

**Resolved since last version, kept here for the audit trail:**
- Data Extraction request/response format — ✅ CONFIRMED (5.1)
- Data Extraction confidence scale and structure — ✅ CONFIRMED (5.1.1)
- Whether hackathon free credits cover extraction + signing + Viewer — ✅ CONFIRMED, all four granted products share one large credit pool (section 1)
- Whether an actual TrustInvoice invoice, served by the real application, loads correctly through the Viewer — ✅ CONFIRMED (Aug 20, 2026, Phase 0 spike), see section 5.3
- The Viewer auth option is `session`, not `publishableKey` — ✅ CONFIRMED (Aug 20, 2026), section 5.3's snippet corrected
- Vite dev builds require `useCDN: true` (or an explicit `baseUrl`) or `NutrientViewer.load()` throws on asset-path auto-detection — ✅ CONFIRMED (Aug 20, 2026), see section 5.3
- `POST https://api.nutrient.io/sign` endpoint, request/response shape, error codes — ✅ CONFIRMED (5.2)
- Whether `/sign` is synchronous or async — ✅ CONFIRMED synchronous, direct binary PDF response, no job polling (5.2)
- `signatureType`/`cadesLevel` parameters — ✅ CONFIRMED (Aug 25, 2026): part of this endpoint's schema for the visible-placement (CAdES) signing path, per verified guidance from a Nutrient Solutions Engineer, re-tested against a real signed PDF (5.2)
- Visible signature placement for `/sign` (the earlier zero-area `/Rect [0 0 0 0]` problem) — ✅ CONFIRMED (Aug 25, 2026), verified guidance from a Nutrient Solutions Engineer: `signatureType`, `cadesLevel`, `flatten: true`, `position.{pageIndex,rect}`, `appearance.mode: "signatureAndDescription"`, `signatureMetadata`; re-tested against a real signed PDF, non-zero `/Rect` confirmed (5.2)
- Cryptographic signature validity of `/sign`'s output — ✅ CONFIRMED via independent read-only verification (`openssl smime -verify` / `openssl cms -verify`, byte-level `/ByteRange`/`messageDigest` check, Aug 22-23, 2026), see section 5.2
- Exact Viewer npm package name — ✅ CONFIRMED, `@nutrient-sdk/viewer`, version 1.17.0 (4, 5.3)
- Basic publishable-key Viewer flow (`NutrientViewer.load()`, client-safe key, URL/File/ArrayBuffer document loading, Vite + TypeScript setup) — ✅ CONFIRMED (5.3)

Nothing still marked ⚠️ or 🔲 above should be built against directly. Run the remaining spike steps in section 11 first.

---

## 13. Required Validation Test: High-Confidence Wrong Extraction

**This is not a hypothetical edge case, it was observed directly during real testing on Aug 19, 2026, and it is direct evidence for the entire premise of the Trust Decision Engine.**

**What happened:** A test document (an emergency-department billing worksheet, deliberately messy) contained a line item whose original charge, $5,400, was struck through and hand-corrected to $1,850, with an annotation noting the line was voided and replaced. The document's own stated subtotal was $4,300, which is consistent with $350 + $2,100 + $1,850.

The extraction returned the **old, superseded value, $5,400**, for that line item's fee, at a **confidence of 0.95**, its highest observed confidence tier. Summed against the other two line items, this produces $350 + $2,100 + $5,400 = $7,850, which does not match the document's own stated subtotal of $4,300.

**Why this matters:** the extractor was not uncertain. It was confident and wrong. Confidence alone, no matter how high, would have let this field through as Auto-approved. Only a deterministic validation rule (line items must sum to the stated subtotal) catches it.

**Required test case, must pass before the Trust Decision Engine is considered complete:**

```
Input:    A document containing a corrected or struck-through financial value,
          where extraction may plausibly return the old, superseded value.
Expected: Extraction may return the old value at high confidence (this is expected
          model behavior, not a bug to "fix" on the extraction side).
Required: TrustInvoice's line-items-sum-to-subtotal validation rule must catch the
          resulting mismatch and route the field to Blocked, regardless of the
          reported confidence score.
```

**Test fixture:** keep the actual accident-report-style document (or a constructed equivalent with the same pattern: a struck-through/corrected financial value plus a stated subtotal that only reconciles with the corrected value) as a permanent fixture in the project's sample-invoices test set. It is a better, more realistic demo sample than anything that would need to be hand-built, and it is the single clearest moment to show in the demo video (PRD section 14, step 5) for proving the Trust Decision Engine's reason for existing.

---

## 14. Optional Enhancements (Not Core Scope)

These were discovered during dashboard exploration and are genuinely useful, but none of them are required to prove the core TrustInvoice concept. Do not spend build time here until the core loop (PRD section 10's build priority: upload → extract → validate → decide → review → resolve → sign → audit) is solid end to end.

- **Document-type pre-check via Classify.** The Data Extraction Studio confirmed a separate `Classify` tool: sorts an uploaded document into types you define, with a confidence score (e.g. "is this actually an invoice?"). Could catch a misrouted upload before spending extraction credits on it. A nice robustness addition, not a concept-proving one, TrustInvoice's core value is the trust pipeline after extraction, not upload validation.
- **PDF Accessibility API.** Exists as a fourth granted product (autotag/validate PDFs for accessibility workflows). Not relevant to invoices or the trust pipeline. No action needed.
- **Processor API async jobs.** The confirmed `GET /async/jobs/{jobId}` and `/result` endpoints suggest some Processor operations support or require async polling. `/sign` itself is confirmed synchronous (section 5.2) and does not need this, but other operations might.
- **Viewer JWT flow via `POST /tokens`.** The primary Viewer approach for TrustInvoice is the client-safe publishable key (section 5.3), which needs no backend involvement per session. The JWT flow is confirmed to exist and to work, and remains available as an advanced alternative if a future need arises for tighter per-session scoping (restricting a token to one specific document, a short custom expiry, or narrower allowed operations than the publishable key permits). Not needed for the hackathon build, worth remembering it's there rather than re-discovering it later.
