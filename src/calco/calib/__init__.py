"""Calibración de escala. Todos los niveles producen el mismo objeto `Calibration`, que convierte
coordenadas de imagen (px) a mm sobre el plano del papel y viceversa."""

from .core import Calibration, LEVELS, from_dpi, from_two_points  # noqa: F401
