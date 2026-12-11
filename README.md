# CalcoCad

Convierte la foto o el escaneo de un **calco a lápiz** de una pieza real en **SVG y DXF a escala 1:1 en
milímetros**, listos para OrcaSlicer, FreeCAD o Fusion 360.

La idea es simple: pones la pieza sobre una hoja, la rodeas con lápiz, la retiras y le tomas una foto o la
escaneas. CalcoCad encuentra el contorno, lo pasa a milímetros y te entrega un archivo de CAD para
reproducir la pieza o diseñar algo que encaje con ella (un repuesto, una tapa, un soporte, una funda).

Todo corre en tu computador: no hay cuenta, nube ni envío de imágenes.

<p align="center">
  <img src="docs/img/foto_plantilla.jpg" width="46%" alt="Foto inclinada de una hoja con la plantilla de marcadores y cuatro piezas calcadas, con los contornos detectados encima">
  <img src="docs/img/escaneo.jpg" width="52%" alt="Escaneo con cuatro piezas calcadas, sus agujeros y los contornos detectados">
</p>
<p align="center"><sub>Contornos detectados sobre una foto con plantilla y sobre un escaneo (imágenes sintéticas de prueba). En ámbar, los tramos donde el lápiz se levantó y se reconstruyeron.</sub></p>

## Qué hace

- **Respeta el borde real.** El borde de la pieza es el borde del trazo que la tocó: el borde interior de
  la línea en el contorno exterior y el exterior del anillo en un agujero calcado por dentro.
- **Calibra sola** con lo que encuentre en la imagen, de la referencia más precisa a la menos precisa:
  plantilla impresa con marcadores (corrige perspectiva y distorsión de lente), DPI del escaneo, hoja de
  tamaño conocido o un cuadro dibujado con regla. Si duda, te pide un clic, 4 esquinas o 2 puntos.
- **Repara el calco**: une los huecos donde se levantó el lápiz, reconstruye esquinas que la punta
  redondeó y avisa en rojo los contornos que quedaron abiertos.
- **Varias piezas por hoja**, aunque unas estén calcadas con más fuerza que otras. Ignora el cuadro de
  referencia, los marcadores y el texto escrito en la hoja.
- **Geometría lista para fabricar**: réplica sólida, pared interior o exterior de espesor fijo, holgura
  para el ensamble, compensación del sesgo de tu lápiz, agujeros por medida y ajuste opcional a rectas y
  arcos exactos.
- **Exporta** SVG (Bézier o arcos, en mm) y DXF R2010 (polilíneas con arcos o splines, en mm), con cada
  pieza enderezada, más un informe de verificación con la incertidumbre de la escala.

## Inicio rápido

**Windows 11**

1. Descarga el proyecto: `git clone https://github.com/Parra0713/CalcoCad.git` o *Code → Download ZIP*.
2. Doble clic en **`iniciar.bat`**. La primera vez instala [uv](https://docs.astral.sh/uv/), Python 3.12
   y las librerías (unos minutos, con internet solo esa vez). Luego abre el navegador en
   `http://127.0.0.1:8765/`.

Si el antivirus no deja instalar uv, instálalo con `winget install --id=astral-sh.uv -e` y repite el paso 2.

**Linux o macOS**

```bash
git clone https://github.com/Parra0713/CalcoCad.git
cd CalcoCad
./iniciar.sh            # o: uv run calco --puerto 9000 --sin-navegador
```

El servidor solo escucha en `127.0.0.1`, así que nadie más en tu red puede entrar.

## Uso

1. **Calca**: hoja fija con cinta, lápiz lo más vertical posible y pegado al borde de la pieza. Los
   agujeros se calcan por dentro. Pon una referencia en la misma hoja: la plantilla de `plantillas/`
   (impresa al 100 %) o un cuadro dibujado con regla.
2. **Abre la imagen** en la app (JPG, PNG, TIFF, HEIC o WEBP). Un escaneo plano es lo más preciso; si es
   foto, que sea de frente y con luz difusa.
3. **Revisa la calibración.** Si usas un cuadro dibujado, escribe su lado real en *Lado del cuadro* (por
   defecto 20 mm). Si el escaneo no trae los DPI en el archivo, escríbelos y usa *Usar dpi*.
4. **Revisa las piezas.** Clic sobre un lazo para marcarlo como pieza, agujero o "no es pieza". Si una
   pieza no aparece porque su contorno quedó abierto, haz clic dentro de ella y elige *Pieza*: la app lo
   cierra.
5. **Ajusta la geometría** (modo, holgura, suavizado) y **exporta** el SVG, el DXF o el informe.

| Programa | Formato | Al importar |
|---|---|---|
| Fusion 360 | DXF | *Insertar → Insertar DXF* y elige **mm** |
| FreeCAD | DXF | *Archivo → Importar*, luego *Draft a Sketch* |
| OrcaSlicer | SVG | Agrégalo como pieza o volumen negativo |
| Inkscape, láser | SVG | Abrir |

En `ejemplos/prueba_importacion/` hay un cuadrado de 50 mm con un agujero de 10 mm para comprobar que tu
programa importa a la escala correcta.

## Precisión

Medida contra imágenes sintéticas con verdad terreno (detalle en el [manual](docs/MANUAL.md#7-precisión)):

| Captura | Desviación máxima del contorno |
|---|---|
| Escaneo a 300 dpi | ≈ 0.10 mm |
| Escaneo a 600 dpi | ≈ 0.04 mm |
| Foto de celular con la plantilla de marcadores | ≈ 0.08 mm |

A eso se suma el error del calco a mano, normalmente 0.2 a 0.5 mm. La parte sistemática se puede
compensar calcando una moneda o un bloque de medida conocida (*Medir con un objeto conocido*).

## Documentación

- [Manual completo](docs/MANUAL.md): cómo calcar, calibración, modos y holgura, enderezado, formatos,
  precisión, tecnologías, arquitectura y limitaciones.
- [Cambios por versión](CHANGELOG.md).
- [CLAUDE.md](CLAUDE.md): notas para trabajar en el código (invariantes, caché, errores ya corregidos).

## Estructura

```
src/calco/        aplicación (pipeline de imagen, calibración, geometría, exportación, servidor)
src/calco/static/ interfaz web (HTML + canvas + JS, sin compilación)
tests/            pruebas con escenas sintéticas y fotos reales
ejemplos/         imágenes de ejemplo, salidas y archivo de prueba de importación
plantillas/       plantillas de calibración en PDF (Carta, A4, A3)
docs/             manual e imágenes
```

## Desarrollo

```bash
uv sync
uv run pytest -q                                   # 78 pruebas, unos 2-3 minutos
uv run python -m calco.synth --salida ejemplos     # regenera los ejemplos sintéticos
```

Requiere Python 3.12 (uv lo instala). Dependencias principales: FastAPI, OpenCV, NumPy, SciPy,
scikit-image, Shapely, ezdxf, Pillow y fpdf2.

## Licencia

[MIT](LICENSE).
