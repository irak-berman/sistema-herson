# -*- coding: utf-8 -*-
"""
Migración 003. Corrige la alerta de reabastecimiento.

Incidencia detectada en las pruebas funcionales de la actividad 5. Con
el catálogo real cargado, la vista v_por_reabastecer reportaba 762 de
1,447 productos, el 53 por ciento. De esos, 480 nunca habían tenido un
movimiento: son renglones que el archivo de inventario traía en cero y
que el depósito no ha recibido nunca.

Una alerta que señala la mitad del catálogo no la lee nadie, y deja de
servir justo para lo que se construyó. La vista ahora exige que el
producto haya tenido al menos un movimiento, de modo que reporte lo que
se agotó y no lo que nunca se ha manejado. Un producto que sí se vendió
y se quedó en cero sigue apareciendo, que es el caso que importa.

Es idempotente: se puede correr varias veces sin consecuencias.

Uso desde la carpeta del proyecto, con el entorno activado.

    python basedatos/migracion_003.py

Autor: Irak Berman Gutiérrez
Estadía profesional, Ingeniería en Sistemas Computacionales, UVEG
"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

CARPETA = Path(__file__).resolve().parent
sys.path.insert(0, str(CARPETA.parent / 'src'))

from conexion import ruta_de_la_base  # noqa: E402

VISTA = 'v_por_reabastecer'

DEFINICION = """
CREATE VIEW v_por_reabastecer AS
SELECT *
FROM v_existencia
WHERE activo = 1
  AND existencia <= existencia_minima
  AND EXISTS (SELECT 1 FROM movimiento m
              WHERE m.id_producto = v_existencia.id_producto);
"""


def respaldar_antes() -> Path:
    """Crea una copia de la base antes de modificarla."""
    sys.path.insert(0, str(CARPETA))
    import respaldo
    return respaldo.respaldar(verbose=False)


def main() -> int:
    ruta = ruta_de_la_base()
    if not ruta.exists():
        print(f'No existe la base en {ruta}', file=sys.stderr)
        return 1

    cnx = sqlite3.connect(ruta)
    cnx.row_factory = sqlite3.Row
    try:
        actual = cnx.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'view' AND name = ?",
            (VISTA,)).fetchone()

        if actual and 'EXISTS (SELECT 1 FROM movimiento' in actual['sql']:
            print('La vista ya está corregida. No hay nada que hacer.')
            return 0

        antes = cnx.execute(
            f'SELECT COUNT(*) FROM {VISTA}').fetchone()[0] if actual else 0

        copia = respaldar_antes()
        print(f'Respaldo previo: {copia.name}')

        cnx.execute(f'DROP VIEW IF EXISTS {VISTA}')
        cnx.executescript(DEFINICION)
        cnx.commit()

        despues = cnx.execute(f'SELECT COUNT(*) FROM {VISTA}').fetchone()[0]
        print(f'Vista {VISTA} recreada.')
        print(f'  Productos reportados antes  : {antes:,}')
        print(f'  Productos reportados después: {despues:,}')
        print(f'  Dejan de reportarse         : {antes - despues:,} '
              f'productos que nunca han tenido movimiento')

        integridad = cnx.execute('PRAGMA integrity_check').fetchone()[0]
        print(f'Integridad: {integridad}')
        return 0 if integridad == 'ok' else 1
    finally:
        cnx.close()


if __name__ == '__main__':
    raise SystemExit(main())
