# App Flow: TrustInvoice
### Screens, Navigation, and User Journeys
### Companion document to PRD_TrustInvoice.md and Technical_Requirements_TrustInvoice.md

**Status:** Draft v1

---

## 1. Overview

TrustInvoice is a single-purpose flow, not a multi-section dashboard app. One invoice goes in, one verified invoice comes out, and the app's job is to make the in-between steps (extraction, validation, review, signing) visible and easy to act on. This keeps the screen count small on purpose, a hackathon judge should be able to understand the whole app in the time it takes to watch the demo.

---

## 2. Screens / Pages

| # | Screen | Purpose |
|---|---|---|
| 1 | Upload | Entry point. Drag-and-drop or file picker for a PDF invoice. |
| 2 | Processing | Shown while extract → validate → decide are running. No user action needed, just status. |
| 3 | Trust Check Summary | The core screen. Shows the field count, the three-state breakdown, and the list of reasons for anything flagged. |
| 4 | Field Detail (drawer, not a full screen) | Opens from the Trust Check summary. Shows one field's extracted value, confidence, validation result, and reason, with Confirm/Correct actions. |
| 5 | Finalize Confirmation (modal, not a full screen) | A short "are you sure" step before signing, since signing is not undoable. |
| 6 | Signed / Success | Shown after signing completes. Links to the signed document and the audit trail. |
| 7 | Audit Trail | Full log for one processed invoice: extraction results, validation results, every human action, timestamps. |
| 8 | History (stretch, only if batch upload gets built) | List of previously processed invoices in the current session, each linking back to its own Trust Check Summary / Audit Trail. |

Screens 4 and 5 are overlays on top of screen 3, not separate routes, see section 8.

---

## 3. Navigation Structure

This app does not need a sidebar. It is a single linear flow per invoice, so the navigation is deliberately minimal:

```
┌─────────────────────────────────────────┐
│  TrustInvoice          [ New Upload ]    │   <- simple header, always visible
├─────────────────────────────────────────┤
│                                           │
│           (current screen content)       │
│                                           │
└─────────────────────────────────────────┘
```

- **Header:** App name on the left, a single "New Upload" button on the right, visible on every screen except Upload itself. Clicking it returns to the empty Upload screen and clears the current invoice from view (does not delete data, just navigates away).
- **No sidebar, no tabs, no deep menu.** If the History screen (stretch goal) gets built, it becomes a second header link: "History." Otherwise the header stays a single button.
- **Back navigation:** Only needed inside the Field Detail drawer and the Finalize Confirmation modal, both close with an explicit close action (X button or Escape key), returning to the Trust Check Summary underneath. There is no multi-level back stack to manage because there are no nested full-page routes.

---

## 4. Entry Point

The user lands directly on the **Upload screen**. There is no landing/marketing page, no login gate, no onboarding sequence, this is a working tool, not a product with a funnel. First-time and every-time experience is the same: an empty upload area with a short one-line description of what the tool does.

---

## 5. Auth Flow

**Not applicable for this build.** The PRD explicitly puts multi-user accounts, login, and permissions out of scope (see PRD section 7.3). There is no signup, no onboarding sequence, no dashboard-behind-a-login. Every session is effectively a single implicit user.

If TrustInvoice extends beyond the hackathon, auth would need to be added before the History screen (section 2, item 8) could persist data per user rather than per session, worth a one-line mention in the pitch as a "next step," not something to build now.

---

## 6. Key User Journeys

### Journey 1: Clean invoice, no review needed (happy path)

```
Upload screen
   |  drop invoice.pdf
   v
Processing (extract -> validate -> decide)
   |  auto-advances when done
   v
Trust Check Summary
   |  12/12 fields, all Auto-approved, 0 flagged
   |  "Finalize & Sign" button is enabled immediately
   v
Finalize Confirmation (modal)
   |  user confirms
   v
Signed / Success screen
   |  shows signed document + audit trail link
```

### Journey 2: Some fields need review or are blocked (the core demo path)

```
Upload screen
   |  drop invoice.pdf
   v
Processing
   v
Trust Check Summary
   |  8 Auto-approved, 3 Human review required, 1 Blocked
   |  "Finalize & Sign" button is disabled, greyed out
   |  reason list shown: "Total does not match line items", etc.
   |
   |  user clicks a reason
   v
Field Detail drawer (overlay)
   |  shows Extracted / Confidence / Validation / Reason
   |
   |  user picks Confirm -----------------\
   |  or picks Correct                     |
   |     -> inline input appears           |
   |     -> user types corrected value     |
   |     -> user saves                     |
   v                                       v
Drawer closes, returns to Trust Check Summary
   |  counts update, this field now counts as resolved
   |  repeat for each remaining flagged field
   v
Once every Review and Blocked field is resolved:
   "Finalize & Sign" button becomes enabled
   v
Finalize Confirmation -> Signed / Success
```

### Journey 3: Something goes wrong (error path)

```
Upload screen
   |  drop a file
   v
Processing
   |  DWS extraction call fails, or times out, or file is invalid
   v
Error state shown in place of the Trust Check Summary
   |  plain-language message + "Try Again" button
   |  "Try Again" re-attempts the same file, does not force a re-upload
```

---

## 7. Edge Cases

| Situation | What the user sees |
|---|---|
| Upload screen, before any file is added | Empty state: drag-and-drop area, one line of instructions, no data on screen |
| File is uploading | A short progress indicator on the Upload screen itself, before moving to Processing |
| Extraction / validation / decision running | Processing screen with simple step labels ("Reading document," "Checking totals," "Deciding") so it doesn't look frozen |
| Extraction returns fewer fields than expected (e.g. 10 of 12) | Trust Check Summary shows the coverage line as "10 fields extracted out of 12 (10/12)," and the 2 missing fields appear in the flagged list with a reason like "Field could not be found in the document," routed to Human review required, not silently dropped |
| Zero fields flagged | Trust Check Summary shows a clean state: all green, "Finalize & Sign" enabled right away, no empty "Why?" list rendered at all (don't show an empty section header with nothing under it) |
| All fields flagged | Same summary layout, just a longer reason list, no special-case screen needed |
| Wrong file type or oversized file | Rejected at the Upload screen itself, before any DWS call is made, with a clear inline message (see Technical Requirements section 10 for the size/type check this depends on) |
| DWS extraction or signing call fails | Error state (Journey 3), never a blank screen or a silent failure |
| User tries to Finalize before all flagged fields are resolved | The button stays visually disabled, don't rely on a click producing an error message, prevent the click from doing anything in the first place |
| User corrects a field to a value that still fails validation | Re-run the specific validation rule for that field on save, if it still fails, keep it in the flagged list with the reason, don't let a bad correction silently pass through |

---

## 8. Modal / Drawer / Overlay Interactions

- **Field Detail: a drawer, not a full page.** It slides in (from the right, for example) over a dimmed Trust Check Summary. This keeps the summary counts visible in context and makes it clear the user is looking at one field within the bigger picture, not navigating away from it.
- **Correct action, inline within the drawer.** Clicking "Correct" reveals a text input in place, rather than opening yet another overlay on top of the drawer. Keep overlay nesting to one level deep.
- **Confirm action needs no extra confirmation step.** It is low-risk (accepting the AI's extracted value as-is), a single click plus a brief acknowledgment (e.g. a toast message) is enough.
- **Finalize & Sign needs a confirmation modal.** Signing is the one action in this app that is not easily undone, so it gets a short "you are about to digitally sign this document" modal with a clear confirm/cancel, distinct from the lighter-weight Field Detail drawer.
- **Only one overlay open at a time.** The Field Detail drawer and the Finalize Confirmation modal never stack, Finalize is only reachable from the Trust Check Summary itself, not from inside the drawer.

---

## 9. Redirect Logic

| Action | Result |
|---|---|
| Drop/select a valid file on Upload | Moves to Processing automatically |
| Processing completes | Moves to Trust Check Summary automatically |
| Click a flagged reason in the "Why?" list | Opens Field Detail drawer over the Summary, does not navigate away |
| Click Confirm in the drawer | Drawer closes, returns to Summary, counts refresh |
| Click Correct, then Save in the drawer | Drawer closes, returns to Summary, counts refresh, corrected value now shown |
| Close the drawer without acting | Returns to Summary unchanged, field stays flagged |
| All flagged fields resolved | Finalize & Sign button becomes enabled on the Summary, no navigation happens on its own |
| Click Finalize & Sign | Opens the Finalize Confirmation modal |
| Confirm in the Finalize modal | Calls the verified Nutrient signing integration, moves to Signed / Success on completion |
| Cancel in the Finalize modal | Closes the modal, returns to Summary, nothing is sent to DWS |
| Click "View Audit Trail" on the Success screen | Moves to the Audit Trail screen for this invoice |
| Click "New Upload" in the header, from any screen | Returns to the empty Upload screen |
| Any DWS call fails at any step | Stays on the current screen, shows the Error state (section 7), "Try Again" retries the same step, no forced redirect back to Upload |
