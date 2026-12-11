"""Scale calibration. Every level produces the same `Calibration` object, which converts image
coordinates (px) to mm on the paper plane and back."""

from .core import Calibration, LEVELS, from_dpi, from_two_points  # noqa: F401
