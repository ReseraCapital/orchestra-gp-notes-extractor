"""Strip diagonal watermark overlays from PDFs before Docling parsing.

Some GPs (e.g. Ares) distribute reports with a per-recipient watermark such as
``Confidential / Mira Shah / SMC Ltd. / Sep 29, 2025 / 3:30 AM EDT``. The
watermark is real, selectable text — not an image — packaged in a full-page
Form XObject that the page draws under a rotated CTM (~35 deg). Because the
diagonal text band passes geometrically through table cells, Docling assigns
the watermark glyphs to whichever cell bbox they land in, corrupting company
names and numbers (e.g. "Unifi" gets overwritten, "3.05" becomes "3.05 Mira").

The fix is surgical: find every Form XObject that is invoked under a rotated /
skewed CTM and contains text, then blank that form's content stream. The
underlying horizontal page text (tables, body) is never touched. On PDFs with
no such overlay this is a no-op.
"""

from pathlib import Path

import pikepdf
from pikepdf import Name, Pdf, parse_content_stream

# |off-diagonal / scale| above this => the CTM rotates/skews the form (watermark).
_ROT_TOL = 0.02


def _mat_mul(m, n):
    a, b, c, d, e, f = m
    a2, b2, c2, d2, e2, f2 = n
    return (
        a * a2 + b * c2,
        a * b2 + b * d2,
        c * a2 + d * c2,
        c * b2 + d * d2,
        e * a2 + f * c2 + e2,
        e * b2 + f * d2 + f2,
    )


def _is_rotated(m) -> bool:
    a, b, c, d, _e, _f = m
    scale = max(abs(a), abs(b), abs(c), abs(d), 1e-6)
    return (abs(b) + abs(c)) / scale > _ROT_TOL


def _form_has_text(xobj) -> bool:
    try:
        return any(
            str(operator) in ("Tj", "TJ", "'", '"')
            for _operands, operator in parse_content_stream(xobj)
        )
    except Exception:
        return False


def _rotated_form_objgens(page) -> set:
    """Object ids of Form XObjects this page draws under a rotated CTM."""
    xobjs = page.get("/Resources", {}).get("/XObject", {})
    if not xobjs:
        return set()
    flagged = set()
    ctm_stack, ctm = [], (1, 0, 0, 1, 0, 0)
    for operands, operator in parse_content_stream(page):
        op = str(operator)
        if op == "q":
            ctm_stack.append(ctm)
        elif op == "Q":
            ctm = ctm_stack.pop() if ctm_stack else (1, 0, 0, 1, 0, 0)
        elif op == "cm":
            ctm = _mat_mul(tuple(float(x) for x in operands), ctm)
        elif op == "Do":
            xo = xobjs.get(str(operands[0]))
            if (
                xo is not None
                and xo.get("/Subtype") == Name("/Form")
                and _is_rotated(ctm)
                and _form_has_text(xo)
            ):
                flagged.add(xo.objgen)
    return flagged


def strip_watermark(src: str | Path, dst: str | Path) -> int:
    """Write a de-watermarked copy of ``src`` to ``dst``.

    Returns the number of distinct watermark form objects neutralized (0 if the
    PDF has no rotated text overlay, in which case ``dst`` is a faithful copy).
    """
    src, dst = Path(src), Path(dst)
    pdf = Pdf.open(src)
    flagged: set = set()
    for page in pdf.pages:
        flagged |= _rotated_form_objgens(page)
    if flagged:
        for page in pdf.pages:
            xobjs = page.get("/Resources", {}).get("/XObject", {}) or {}
            for _name, xo in xobjs.items():
                if xo.objgen in flagged and xo.read_bytes() != b"":
                    xo.write(b"")
    pdf.save(dst)
    pdf.close()
    return len(flagged)
