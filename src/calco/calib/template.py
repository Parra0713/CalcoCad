"""Plantilla imprimible con marcadores AprilTag 36h11 (Nivel 0).

Disposición (mm, origen arriba a la izquierda, Y hacia abajo):
- Marcadores de 14 mm (8 celdas de 1.75 mm con el borde negro) alrededor del borde, a 10 mm del
  canto del papel. El centro queda libre para calcar.
- Franja de información abajo: regla de 100 mm, cuadros de verificación de 10 y 20 mm y texto.
- Zona de trabajo: rectángulo interior. Todo lo que quede fuera de ella se ignora como pieza.
Cada tamaño de papel usa un rango propio de identificadores, así la detección sabe qué plantilla es.
"""

from __future__ import annotations

import io
from dataclasses import dataclass, field

import cv2
import numpy as np

PAPERS = {
    "carta": ("Carta", 215.9, 279.4, 0),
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
    """Matriz 8×8 (con borde) de celdas: True = negro."""
    img = cv2.aruco.generateImageMarker(_dictionary(), int(marker_id), 8, borderBits=1)
    return img < 128


@dataclass
class TemplateLayout:
    key: str
    name: str
    W: float
    H: float
    first_id: int
    markers: dict = field(default_factory=dict)  # id → (x, y) esquina superior izquierda en mm
    work_zone: tuple = (0, 0, 0, 0)  # x0, y0, x1, y1
    info_zone: tuple = (0, 0, 0, 0)
    squares: list = field(default_factory=list)  # (x_centro, y_centro, lado) medidos en el eje
    ruler: tuple = (0, 0, 100)  # x0, y, largo

    def marker_corners_mm(self, mid: int) -> np.ndarray:
        x, y = self.markers[mid]
        s = MARKER
        return np.array([[x, y], [x + s, y], [x + s, y + s], [x, y + s]], float)

    def work_polygon_mm(self, inset: float = 0.0) -> np.ndarray:
        x0, y0, x1, y1 = self.work_zone
        return np.array([[x0 + inset, y0 + inset], [x1 - inset, y0 + inset], [x1 - inset, y1 - inset], [x0 + inset, y1 - inset]], float)

    # ------------------------------------------------------------------ dibujo
    def _black_rects(self):
        """Rectángulos negros (x, y, w, h) en mm: marcadores fusionados por filas."""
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
        """Líneas finas (regla y cuadros) como rectángulos (x, y, w, h)."""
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
        """Dibuja la plantilla en una máscara (255 = negro) a `px_per_mm` (bordes de píxel en enteros)."""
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
            # Pequeño solape (0.02 mm) para que el visor no muestre filetes blancos entre celdas.
            pdf.rect(x - 0.01, y - 0.01, w + 0.02, h + 0.02, style="F")
        for x, y, w, h in self._line_rects():
            pdf.rect(x, y, w, h, style="F")
        pdf.set_text_color(0, 0, 0)
        # Números de la regla
        x0, yr, L = self.ruler
        pdf.set_font("Helvetica", size=6)
        for k in range(0, int(L) + 1, 10):
            pdf.text(x0 + k - (0.8 if k < 10 else 1.5), yr + 3.2, str(k))
        pdf.text(x0, yr + 7.0, tr("pdf.ruler"))
        for cx, cy, side in self.squares:
            pdf.text(cx - 2.5, cy + side / 2 + 3.2, f"{side:.0f} mm")
        # Encabezado entre los marcadores superiores
        pdf.set_font("Helvetica", style="B", size=8)
        ty = MARGIN + MARKER + 2.6
        pdf.text(self.work_zone[0], ty, tr("pdf.title", name=i18n.localize(paper_label(self.key), lang)))
        pdf.set_font("Helvetica", size=6.5)
        pdf.text(self.work_zone[0], ty + 3, tr("pdf.instructions"))
        # Esquinas de la zona de trabajo (marcas en gris, fuera de la zona)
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
    for x in xs:  # fila superior
        tl.markers[mid] = (float(x), MARGIN)
        mid += 1
    for x in xs:  # fila inferior
        tl.markers[mid] = (float(x), H - MARGIN - MARKER)
        mid += 1
    for y in ys[1:-1]:  # columnas laterales (sin esquinas)
        tl.markers[mid] = (MARGIN, float(y))
        mid += 1
        tl.markers[mid] = (W - MARGIN - MARKER, float(y))
        mid += 1
    inner = MARGIN + MARKER + GAP
    info_y1 = H - inner
    info_y0 = info_y1 - INFO_H
    head = 6.0  # texto bajo la fila superior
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


def _selftest_png(key="carta", px_per_mm=6.0) -> bytes:  # pragma: no cover - utilidad de depuración
    tl = layout(key)
    m = np.zeros((int(tl.H * px_per_mm), int(tl.W * px_per_mm)), np.uint8)
    tl.rasterize(m, px_per_mm)
    ok, enc = cv2.imencode(".png", 255 - m)
    return enc.tobytes() if ok else b""


__all__ = ["TemplateLayout", "layout", "all_layouts", "layout_for_id", "pdf_bytes", "PAPERS", "MARKER", "io"]
