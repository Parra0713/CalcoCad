"""Calco → CAD: convierte calcos a mano de piezas reales en SVG/DXF a escala 1:1 en mm.

Convención de coordenadas en todo el paquete:
- Coordenadas de imagen en píxeles con el centro del píxel (fila r, columna c) en (x=c, y=r).
  Es la convención de OpenCV/numpy. El borde del píxel 0 está en x = -0.5.
- Coordenadas de pieza en milímetros sobre el plano del papel (eje Y hacia abajo, como la imagen).
  Los exportadores documentan su propia orientación (SVG: Y abajo; DXF: Y arriba).
"""

__version__ = "1.3.0"
