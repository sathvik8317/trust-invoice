"""Builds the resolved PDF -- the original uploaded PDF with human-corrected
field values redacted and replaced in place, immediately before signing. See
CLAUDE.md Sec 5's Signing section for why /sign's input changed from the
original PDF to this artifact.

The only file that edits PDF content -- routes.py builds the Correction list
from Field rows and calls build_resolved_pdf(); this module has no DB
knowledge, matching CLAUDE.md Sec 16's "one file per concern."

Every call opens a *fresh* copy of the original PDF bytes -- corrections are
never applied to an already-edited PDF. This is what guarantees a field's
redact+replace can never be applied twice, or land on top of a previous
edit: routes.py always re-reads job.stored_path (the untouched original) and
rebuilds the resolved PDF from scratch on every finalize attempt.

Replacement is a two-step per page: (1) a text-free redaction annotation
whites out the original glyphs, then after apply_redactions() (2) the new
value is drawn with page.insert_text() at the *exact* baseline, size, colour
and font of the value it replaces. The earlier approach put the text inside
the redaction annotation itself, but PyMuPDF shrinks that text to fit the
annotation rect -- a 10pt value came out at 7.5pt, visibly smaller than the
rest of the row. insert_text() honours the size exactly.
"""
import re
from dataclasses import dataclass

import pymupdf

# A printed amount that carries its unit on the same span, e.g.
# "5,400.00 USD". Group 1 is the unit -- kept on the replacement so a
# corrected line item still reads "1850 USD", not "1850". Deliberately
# strict: only a bare number followed by a short unit token matches, so a
# label like "Invoice Number: INV-..." is never mistaken for value+unit.
_VALUE_WITH_UNIT = re.compile(r"^\s*[-+]?[$€£¥]?\s*\d[\d,]*(?:\.\d+)?\s+([A-Za-z]{1,4}|[$€£¥])\s*$")

FILL_WHITE = (1, 1, 1)
DEFAULT_FONTSIZE = 10.0

# Safety bound, not an invented coordinate: DWS's per-field bbox is
# normally tight to a single line of text (~1-1.3% of page height on real
# captured samples). Observed for real on sample_invoice_math_mismatch.pdf:
# tax_amount's bbox came back as the *whole* totals block (subtotal/tax/
# total together, ~6% of page height) rather than its own line -- a known
# DWS bbox-precision gap for that field, not a bug in this module. Applying
# a redaction at that scale would erase the surrounding, uncorrected fields
# too, violating "preserve the rest of the invoice unchanged." A correction
# whose bbox is implausibly tall for a single value is skipped here (the
# resolved_value/JSON/decision are entirely unaffected -- only this
# field's cosmetic PDF edit is), rather than risk a destructive edit.
MAX_BBOX_HEIGHT_FRACTION_OF_PAGE = 0.05


@dataclass
class Correction:
    """One field's redact+replace instruction. bbox and the DWS page
    dimensions are exactly what's already stored on the Field row / in
    job.raw_extraction's output.pages[] -- CLAUDE.md Sec 5's Response
    structure note. No new coordinate source is invented here.

    original_value (the field's own already-stored raw value, before
    correction) is optional -- used only to search for a tighter target
    rect within a coarse bbox (see _refine_rect); when absent, the bbox is
    used as-is (subject to the implausibly-tall safety check)."""

    page_index: int
    bbox: dict  # {"x", "y", "width", "height"} in DWS's own render resolution
    new_value: str
    dws_page_width: float
    dws_page_height: float
    original_value: str | None = None


@dataclass
class _TextStyle:
    """The visual style of the original value being replaced, read straight
    off its span in the source PDF so the replacement matches it exactly."""

    fontsize: float
    fontname: str  # a PyMuPDF built-in name ("helv", "hebo", ...)
    color: tuple[float, float, float]
    baseline_y: float
    span_right_x: float  # right edge of the whole original span (may include a unit)
    suffix: str  # trailing unit text on that span, e.g. "USD" (often "")


class PdfResolveError(Exception):
    """Any failure building the resolved PDF."""


def build_resolved_pdf(original_pdf_bytes: bytes, corrections: list[Correction]) -> bytes:
    """Returns new PDF bytes with each correction's value redacted and the
    new value drawn in its place at the original's exact size/baseline.
    Corrections with an out-of-range page_index are skipped rather than
    raised -- defensive only, routes.py's own field/page bounds are already
    validated before a Correction is built."""
    if not corrections:
        return original_pdf_bytes

    try:
        doc = pymupdf.open(stream=original_pdf_bytes, filetype="pdf")
    except Exception as exc:  # pymupdf raises its own exception types for a bad stream
        raise PdfResolveError(f"Could not open the original PDF: {exc}") from exc

    by_page: dict[int, list[Correction]] = {}
    for correction in corrections:
        by_page.setdefault(correction.page_index, []).append(correction)

    try:
        for page_index, page_corrections in by_page.items():
            if page_index < 0 or page_index >= doc.page_count:
                continue
            page = doc[page_index]

            # Collect the replacements first, whiting out each original as we
            # go; the new text is drawn only after apply_redactions() has
            # actually removed the old glyphs.
            replacements: list[tuple[str, _TextStyle, float]] = []
            for correction in page_corrections:
                rect = _dws_bbox_to_page_rect(page, correction)
                refined = _refine_rect_by_searching_original_value(page, rect, correction.original_value)
                if refined is not None:
                    rect = refined
                elif _bbox_implausibly_tall(correction):
                    continue

                style = _original_text_style(page, rect)
                if style is None:
                    # Nothing to match against in the target region -- skip
                    # this field's cosmetic PDF edit (its resolved_value /
                    # JSON / decision are unaffected).
                    continue

                erase_rect = _widen_for_row_decorations(page, rect)
                page.add_redact_annot(erase_rect, fill=FILL_WHITE)

                # apply_redactions removes glyphs per-character, so a unit
                # suffix ("... USD") on the same span survives unless the
                # erase rect reaches the span's right edge. Re-draw the
                # suffix only when it was actually erased -- otherwise it
                # would be doubled.
                suffix_erased = bool(style.suffix) and erase_rect.x1 >= style.span_right_x - 1
                new_text = f"{correction.new_value} {style.suffix}" if suffix_erased else correction.new_value

                width = pymupdf.get_text_length(new_text, fontname=style.fontname, fontsize=style.fontsize)
                right_edge = style.span_right_x if suffix_erased else rect.x1
                # Right-align to where the original ended, but never let a
                # longer replacement spill left past where the original
                # value started (it would land on the field's label).
                x = max(rect.x0, right_edge - width)
                replacements.append((new_text, style, x))

            page.apply_redactions()

            for new_text, style, x in replacements:
                page.insert_text(
                    (x, style.baseline_y),
                    new_text,
                    fontname=style.fontname,
                    fontsize=style.fontsize,
                    color=style.color,
                )

        return doc.tobytes()
    except PdfResolveError:
        raise
    except Exception as exc:
        raise PdfResolveError(f"Could not apply corrections to the PDF: {exc}") from exc
    finally:
        doc.close()


def _bbox_implausibly_tall(correction: Correction) -> bool:
    if not correction.dws_page_height:
        return False
    return (correction.bbox["height"] / correction.dws_page_height) > MAX_BBOX_HEIGHT_FRACTION_OF_PAGE


def _dws_bbox_to_page_rect(page: "pymupdf.Page", correction: Correction) -> "pymupdf.Rect":
    """Same ratio-scale technique already verified for the direct Nutrient
    Viewer highlight (frontend/src/components/PdfViewer.jsx): DWS's bbox and
    a PDF page's own coordinate space share the same top-left origin
    (independently confirmed for PyMuPDF too -- page.get_text("words") on a
    real sample returns the topmost text at the smallest y), so converting
    between them is a plain ratio by each side's own page width/height. No
    axis flip, no invented transform."""
    scale_x = page.rect.width / correction.dws_page_width
    scale_y = page.rect.height / correction.dws_page_height
    bbox = correction.bbox
    return pymupdf.Rect(
        bbox["x"] * scale_x,
        bbox["y"] * scale_y,
        (bbox["x"] + bbox["width"]) * scale_x,
        (bbox["y"] + bbox["height"]) * scale_y,
    )


def _refine_rect_by_searching_original_value(page: "pymupdf.Page", rect: "pymupdf.Rect", original_value):
    """DWS's bbox is normally tight to a single value, but is occasionally
    coarse -- observed for real on sample_invoice_math_mismatch.pdf, where
    tax_amount's bbox came back as the whole totals block rather than its
    own line. Rather than guess a smaller region, search *inside* the
    field's own (possibly coarse) bbox for the field's own already-known raw
    value text -- real page content, not an invented coordinate, and scoped
    to a region the bbox already legitimately claims. Tries a couple of
    common numeric-formatting variants since the printed text is usually
    formatted (e.g. "480.00") while the stored raw value may not be (e.g.
    "480"). Returns None (use the bbox as scaled, subject to the
    implausibly-tall safety check) when no unique match is found."""
    if not original_value:
        return None
    candidates = [str(original_value)]
    try:
        numeric = float(original_value)
        candidates = [f"{numeric:,.2f}", f"{numeric:.2f}", str(original_value)]
    except (TypeError, ValueError):
        pass

    for candidate in candidates:
        matches = page.search_for(candidate, clip=rect)
        if len(matches) == 1:
            return matches[0]
    return None


def _widen_for_row_decorations(page: "pymupdf.Page", rect: "pymupdf.Rect") -> "pymupdf.Rect":
    x0, y0, x1, y1 = rect.x0, rect.y0, rect.x1, rect.y1
    for drawing in page.get_drawings():
        d = drawing["rect"]
        y_mid = (d.y0 + d.y1) / 2
        # Same row (vertical center falls within this field's own bbox, a
        # small tolerance for rounding) and horizontally touching or
        # overlapping it -- never a line elsewhere on the page.
        if rect.y0 - 2 <= y_mid <= rect.y1 + 2 and d.x1 >= rect.x0 - 2 and d.x0 <= rect.x1 + 2:
            x0, y0 = min(x0, d.x0), min(y0, d.y0)
            x1, y1 = max(x1, d.x1), max(y1, d.y1)
    return pymupdf.Rect(x0, y0, x1, y1)


def _original_text_style(page: "pymupdf.Page", rect: "pymupdf.Rect") -> "_TextStyle | None":
    """Reads the size, colour, font, weight and baseline of the value being
    replaced, straight off its span in the source PDF, so the replacement
    can be drawn to match it exactly. Picks the span that overlaps `rect`
    most (the value, not a stray neighbouring label) and reads its *full*
    untruncated text -- get_text(clip=) would chop off a trailing unit like
    " USD". Returns None when nothing overlaps (e.g. a field blank/missing
    in the original extraction) -- the caller then skips that cosmetic edit."""
    best = None
    best_overlap = 0.0
    for block in page.get_text("dict").get("blocks", []):
        for line in block.get("lines", []):
            for span in line.get("spans", []):
                if not span.get("text", "").strip():
                    continue
                inter = pymupdf.Rect(span["bbox"]) & rect
                overlap = 0.0 if inter.is_empty else inter.get_area()
                if overlap > best_overlap:
                    best, best_overlap = span, overlap

    if best is None:
        return None

    color_int = best.get("color", 0)
    origin = best.get("origin") or (best["bbox"][0], best["bbox"][3])
    match = _VALUE_WITH_UNIT.match(best.get("text", ""))
    return _TextStyle(
        fontsize=float(best.get("size") or DEFAULT_FONTSIZE),
        fontname=_builtin_font(best.get("font", "")),
        color=(
            ((color_int >> 16) & 255) / 255,
            ((color_int >> 8) & 255) / 255,
            (color_int & 255) / 255,
        ),
        baseline_y=origin[1],
        span_right_x=best["bbox"][2],
        suffix=match.group(1) if match else "",
    )


def _builtin_font(font_name: str) -> str:
    """Maps a source font name onto the closest PyMuPDF built-in (the ones
    insert_text can use without embedding a font file). Invoices in this
    build are Helvetica; the serif/mono branches are just defensive."""
    name = font_name.lower()
    bold = "bold" in name
    if "times" in name or "serif" in name or "roman" in name:
        return "tibo" if bold else "tiro"
    if "courier" in name or "mono" in name:
        return "cobo" if bold else "cour"
    return "hebo" if bold else "helv"
