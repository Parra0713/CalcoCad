"""Printable template with AprilTag 36h11 markers (Level 0).

Layout (mm, origin top left, Y pointing down):
- 14 mm markers (8 cells of 1.75 mm including the black border) around the edge, 10 mm from the
  edge of the paper. The centre is free for tracing.
- Information strip at the bottom: 100 mm ruler, 10 and 20 mm check squares and text.
- Work area: the inner rectangle. Anything outside it is ignored as a part.
Each paper size uses its own range of ids, so detection knows which template it is.
"""

from __future__ import annotations

import io
from dataclasses import dataclass, field

import cv2
import numpy as np

PAPERS = {
    "letter": ("Carta", 215.9, 279.4, 0),
    "a4": ("A4", 210.0, 297.0, 100),
    "a3": ("A3", 297.0, 420.0, 200),
}

MARGIN = 10.0
MARKER = 14.0
GAP = 4.0
INFO_H = 25.0
DICT_ID = cv2.aruco.DICT_APRILTAG_36h11


def _dictionary():
    return cv2.aruco.getPredefinedDictionary(DICT_ID)


def marker_cells(marker_id: int) -> np.ndarray:
    """8×8 matrix of cells (with border): True = black."""
    img = cv2.aruco.generateImageMarker(_dictionary(), int(marker_id), 8, borderBits=1)
    return img < 128


@dataclass
class TemplateLayout:
    key: str
    name: str
    W: float
    H: float
    first_id: int
    markers: dict = field(default_factory=dict)  # id → (x, y) top left corner in mm
    work_zone: tuple = (0, 0, 0, 0)  # x0, y0, x1, y1
    info_zone: tuple = (0, 0, 0, 0)
    squares: list = field(default_factory=list)  # (x_centre, y_centre, side) measured on the centre line
    ruler: tuple = (0, 0, 100)  # x0, y, length

    def marker_corners_mm(self, mid: int) -> np.ndarray:
        x, y = self.markers[mid]
        s = MARKER
        return np.array([[x, y], [x + s, y], [x + s, y + s], [x, y + s]], float)

    def work_polygon_mm(self, inset: float = 0.0) -> np.ndarray:
        x0, y0, x1, y1 = self.work_zone
        return np.array([[x0 + inset, y0 + inset], [x1 - inset, y0 + inset], [x1 - inset, y1 - inset], [x0 + inset, y1 - inset]], float)

    # ------------------------------------------------------------------ drawing
    def _black_rects(self):
        """Black rectangles (x, y, w, h) in mm: markers merged by rows."""
        rects = []
        c = MARKER / 8.0
        for mid, (x, y) in self.markers.items():
            cells = marker_cells(mid)
            for r in range(8):
                cc = 0
                while cc < 8:
                    if cells[r, cc]:
                        e = cc
                        while e + 1 < 8 and cells[r, e + 1]:
                            e += 1
                        rects.append((x + cc * c, y + r * c, (e - cc + 1) * c, c))
                        cc = e + 1
                    else:
                        cc += 1
        return rects

    def _line_rects(self):
        """Thin lines (ruler and squares) as rectangles (x, y, w, h)."""
        lw = 0.3
        out = []
        for cx, cy, side in self.squares:
            h = side / 2
            out += [(cx - h - lw / 2, cy - h - lw / 2, side + lw, lw), (cx - h - lw / 2, cy + h - lw / 2, side + lw, lw),
                    (cx - h - lw / 2, cy - h - lw / 2, lw, side + lw), (cx + h - lw / 2, cy - h - lw / 2, lw, side + lw)]
        x0, y, L = self.ruler
        out.append((x0, y - lw / 2, L, lw))
        for k in range(int(L) + 1):
            t = 4.0 if k % 10 == 0 else (2.8 if k % 5 == 0 else 1.8)
            out.append((x0 + k - 0.1, y - t, 0.2, t))
        return out

    def rasterize(self, mask: np.ndarray, px_per_mm: float) -> None:
        """Draw the template on a mask (255 = black) at `px_per_mm` (pixel edges on integers)."""
        SH = 8
        for x, y, w, h in self._black_rects() + self._line_rects():
            pts = np.array([[x, y], [x + w, y], [x + w, y + h], [x, y + h]]) * px_per_mm - 0.5
            cv2.fillPoly(mask, [np.round(pts * (1 << SH)).astype(np.int32)], 255, lineType=cv2.LINE_8, shift=SH)

    def to_pdf(self, lang: str = "en") -> bytes:
        from fpdf import FPDF

        from .. import i18n
        from .paper import label as paper_label

        def tr(key, **params):
            # The PDF uses fpdf's core fonts (Latin-1 only): a translation they cannot print falls back to English.
            text = i18n.t(key, lang, **params)
            try:
                text.encode("latin-1")
            except UnicodeEncodeError:
                text = i18n.t(key, i18n.DEFAULT, **params)
            return text

        pdf = FPDF(orientation="P", unit="mm", format=(self.W, self.H))
        pdf.set_auto_page_break(False)
        pdf.set_margins(0, 0, 0)
        pdf.add_page()
        pdf.set_fill_color(0, 0, 0)
        for x, y, w, h in self._black_rects():
            # Small overlap (0.02 mm) so the viewer does not show white hairlines between cells.
            pdf.rect(x - 0.01, y - 0.01, w + 0.02, h + 0.02, style="F")
        for x, y, w, h in self._line_rects():
            pdf.rect(x, y, w, h, style="F")
        pdf.set_text_color(0, 0, 0)
        # Ruler numbers
        x0, yr, L = self.ruler
        pdf.set_font("Helvetica", size=6)
        for k in range(0, int(L) + 1, 10):
            pdf.text(x0 + k - (0.8 if k < 10 else 1.5), yr + 3.2, str(k))
        pdf.text(x0, yr + 7.0, tr("pdf.ruler"))
        for cx, cy, side in self.squares:
            pdf.text(cx - 2.5, cy + side / 2 + 3.2, f"{side:.0f} mm")
        # Header between the top markers
        pdf.set_font("Helvetica", style="B", size=8)
        ty = MARGIN + MARKER + 2.6
        pdf.text(self.work_zone[0], ty, tr("pdf.title", name=i18n.localize(paper_label(self.key), lang)))
        pdf.set_font("Helvetica", size=6.5)
        pdf.text(self.work_zone[0], ty + 3, tr("pdf.instructions"))
        # Corners of the work area (grey marks, outside the area)
        pdf.set_draw_color(170, 170, 170)
        pdf.set_line_width(0.2)
        x0z, y0z, x1z, y1z = self.work_zone
        d, L2 = 2.5, 6.0
        for (cx, cy, sx, sy) in ((x0z, y0z, 1, 1), (x1z, y0z, -1, 1), (x1z, y1z, -1, -1), (x0z, y1z, 1, -1)):
            pdf.line(cx - sx * d, cy - sy * d, cx - sx * d + sx * L2, cy - sy * d)
            pdf.line(cx - sx * d, cy - sy * d, cx - sx * d, cy - sy * d + sy * L2)
        return bytes(pdf.output())


def layout(key: str) -> TemplateLayout:
    name, W, H, first = PAPERS[key]
    tl = TemplateLayout(key=key, name=name, W=W, H=H, first_id=first)
    xs = np.linspace(MARGIN, W - MARGIN - MARKER, 5 if W < 250 else 7)
    ys = np.linspace(MARGIN, H - MARGIN - MARKER, 7 if H < 350 else 9)
    mid = first
    for x in xs:  # top row
        tl.markers[mid] = (float(x), MARGIN)
        mid += 1
    for x in xs:  # bottom row
        tl.markers[mid] = (float(x), H - MARGIN - MARKER)
        mid += 1
    for y in ys[1:-1]:  # side columns (without corners)
        tl.markers[mid] = (MARGIN, float(y))
        mid += 1
        tl.markers[mid] = (W - MARGIN - MARKER, float(y))
        mid += 1
    inner = MARGIN + MARKER + GAP
    info_y1 = H - inner
    info_y0 = info_y1 - INFO_H
    head = 6.0  # text under the top row
    tl.work_zone = (inner, inner + head, W - inner, info_y0 - GAP)
    tl.info_zone = (inner, info_y0, W - inner, info_y1)
    tl.ruler = (inner + 2.0, info_y0 + 8.0, 100.0)
    cy = info_y0 + 11.0
    tl.squares = [(W - inner - 40.0, cy, 10.0), (W - inner - 12.0, cy, 20.0)]
    return tl


def all_layouts() -> list[TemplateLayout]:
    return [layout(k) for k in PAPERS]


def layout_for_id(mid: int) -> TemplateLayout | None:
    for tl in all_layouts():
        if mid in tl.markers:
            return tl
    return None


def pdf_bytes(key: str, lang: str = "en") -> bytes:
    return layout(key).to_pdf(lang)


def _selftest_png(key="letter", px_per_mm=6.0) -> bytes:  # pragma: no cover - debugging helper
    tl = layout(key)
    m = np.zeros((int(tl.H * px_per_mm), int(tl.W * px_per_mm)), np.uint8)
    tl.rasterize(m, px_per_mm)
    ok, enc = cv2.imencode(".png", 255 - m)
    return enc.tobytes() if ok else b""


__all__ = ["TemplateLayout", "layout", "all_layouts", "layout_for_id", "pdf_bytes", "PAPERS", "MARKER", "io"]
