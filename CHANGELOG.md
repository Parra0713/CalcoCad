# Cambios

## 1.3.0

- **Varios objetos con trazos de intensidad distinta.** En escaneos de alta resolución (600+ dpi) el
  resultado final podía quedarse solo con la pieza de trazo más fuerte, aunque la vista previa las
  mostrara todas. A esa resolución el grafito se ve poroso, y un poro que atraviesa el trazo conectaba la
  pieza con el papel. Ahora lo que se ve en la vista previa es lo que sale al final: el grano se suaviza
  antes de segmentar y los poros se rellenan alrededor de cada contorno ya detectado.
- El grosor del trazo se mide bien en escaneos de alta resolución (antes salía a la mitad o menos).
- Ya no se "reconstruyen" tramos sanos de las piezas calcadas con trazo suave. La detección de lápiz
  levantado compara con el grosor del propio contorno y no con el del trazo más fuerte de la hoja.
- **"Pieza" funciona sobre contornos abiertos.** Clic dentro del calco, *Pieza*, y la app une los extremos
  sueltos que lo rodean, del hueco más corto al más largo, hasta cerrarlo. Las uniones se ven en ámbar y
  *Quitar uniones manuales* las deshace.
- Los contornos partidos en varios fragmentos (trazo débil o punteado) se marcan en rojo con su hueco más
  corto para unir. El canto de la hoja contra la mesa ya no aparece como contorno abierto.

## 1.2.0

- **Enderezado automático al exportar.** Cada pieza sale derecha en el SVG/DXF aunque se haya calcado
  girada sobre la hoja. El criterio depende de la forma (ver el manual, sección 5). Junto a los botones de
  exportar se elige *Enderezar al exportar* (por defecto), *Enderezar, lado largo horizontal* o *Exportar
  sin girar*. La lista de piezas muestra el giro que se aplicará y la caja ya enderezada.

## 1.1.0

- Papel con textura fuerte (típico de fotos de celular): el ruido del papel se mide sin las zonas planas y
  con un mapa local, así la textura ya no se confunde con trazo.
- Sombras de borde nítido, tachaduras y objetos oscuros sobre la hoja: el fondo conserva sus bordes y ya no
  aparecen trazos falsos a lo largo de ellos.
- Cuadros superpuestos o cruzados: se encuentran por sus rectas; si hay varios, la app pide elegir.
- Corregido el error interno al mover un control ("A linearring requires at least 4 coordinates"). Una
  pieza que no se puede construir muestra un aviso en la lista en lugar de romper todo.
- No se proponen uniones para puntas de letras o pelitos del trazo.
- El entorno de Python se instala fuera de la carpeta del proyecto.

## 1.0.0

- Primera versión: calibración en cascada (plantilla con marcadores, DPI, hoja, cuadro dibujado, clic,
  4 esquinas, 2 puntos), regla de contacto, unión de huecos del lápiz, modos réplica / pared / trazo
  literal, holgura, sesgo del lápiz y exportación SVG/DXF con informe de verificación.
