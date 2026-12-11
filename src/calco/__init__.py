"""CalcoCad: turns hand tracings of real parts into SVG/DXF at 1:1 scale in mm.

Coordinate convention across the package:
- Image coordinates in pixels with the centre of pixel (row r, column c) at (x=c, y=r).
  This is the OpenCV/numpy convention. The edge of pixel 0 is at x = -0.5.
- Part coordinates in millimetres on the paper plane (Y axis pointing down, like the image).
  The exporters document their own orientation (SVG: Y down; DXF: Y up).
"""

__version__ = "1.3.0"
