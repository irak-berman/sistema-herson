# -*- coding: utf-8 -*-
"""
Simulación de la puesta en operación del sistema.

Las pruebas funcionales verifican reglas una por una. Esta simulación
hace otra cosa: recorre una semana de mostrador completa, en el orden en
que ocurre en el depósito, para ver si el sistema aguanta el día a día y
no sólo los casos aislados. Recibe mercancía de dos proveedores, vende a
lo largo de cinco días en efectivo, transferencia y crédito, cancela una
nota, corrige un error de captura, hace un conteo físico, cobra un
crédito, consulta las alertas y emite las notas en PDF.

La simulación levanta su propia base desde esquema.sql con un catálogo
inventado, y no toca la base del depósito. Esto es a propósito y por dos
razones. La primera es que la salida de esta corrida se entrega como
evidencia, y un documento de portafolio no puede llevar descripciones,
claves de proveedor ni costos del cliente. La segunda es que la base que
Roberto va a usar debe llegar a su primer día sin un solo movimiento
inventado adentro: si la operación se simulara encima de ella, habría
que distinguir después lo simulado de lo real, y esa es justo la clase
de limpieza que sale mal.

El catálogo, los proveedores, los clientes y los importes son ficticios.

Uso desde la carpeta del proyecto, con el entorno activado.

    python pruebas/simulacion_operacion.py

Autor: Irak Berman Gutiérrez
Estadía profesional, Ingeniería en Sistemas Computacionales, UVEG
"""
from __future__ import annotations

import os
import sqlite3
import sys
import tempfile
import textwrap
from datetime import date, timedelta
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / 'src'))

ANCHO = 72
SANGRIA = ' ' * 7


def linea(texto: str, sangria: str = SANGRIA) -> None:
    """Imprime el texto acomodado a un ancho fijo.

    El ancho se fija aquí porque esta salida se copia de la consola para
    la evidencia, y si la terminal corta el renglón se pierde el espacio
    donde cortó y dos palabras aparecen unidas al pegarlas.
    """
    for i, parte in enumerate(textwrap.wrap(texto, width=ANCHO) or ['']):
        print(f'{sangria}{parte}' if i == 0 else f'{sangria}  {parte}')


def titulo(texto: str) -> None:
    print()
    print(texto)


# --------------------------------------------------------------------
# Catálogo inventado. Nombres genéricos de insumos dentales, con cifras
# redondas para que las sumas de la evidencia se puedan comprobar a
# mano. Ninguno corresponde a un producto del depósito.
# --------------------------------------------------------------------
CATEGORIAS = [
    ('Material de restauración', True),
    ('Instrumental', False),
    ('Desechables', True),
]

PROVEEDORES = ['Proveedor Demo Uno', 'Proveedor Demo Dos']

# descripcion, categoria, costo, precio, minima, caducidad
PRODUCTOS = [
    ('Resina fotocurable tono A2', 0, 180.0, 320.0, 3, True),
    ('Resina fotocurable tono A3', 0, 180.0, 320.0, 3, True),
    ('Adhesivo dental frasco 5 ml', 0, 240.0, 430.0, 2, True),
    ('Cemento de ionómero polvo 15 g', 0, 310.0, 540.0, 2, True),
    ('Anestésico en cartucho caja 50', 0, 400.0, 700.0, 4, True),
    ('Fresa de diamante troncocónica', 1, 25.0, 55.0, 10, False),
    ('Fresa de carburo redonda', 1, 22.0, 50.0, 10, False),
    ('Espejo bucal número 5', 1, 45.0, 95.0, 5, False),
    ('Pinza de curación recta', 1, 120.0, 220.0, 3, False),
    ('Explorador doble punta', 1, 60.0, 130.0, 5, False),
    ('Guante de nitrilo caja 100', 2, 150.0, 260.0, 6, False),
    ('Cubrebocas tricapa caja 50', 2, 60.0, 120.0, 8, False),
    ('Eyector de saliva bolsa 100', 2, 35.0, 75.0, 10, False),
    ('Rollo de algodón bolsa 500', 2, 70.0, 140.0, 6, False),
    ('Vaso desechable paquete 100', 2, 40.0, 85.0, 8, False),
]


def unidades_totales(repo) -> float:
    """Suma las unidades en existencia de todo el catálogo."""
    return repo.consultar_una(
        'SELECT COALESCE(SUM(existencia), 0) AS total '
        'FROM v_existencia WHERE existencia > 0')['total']


def productos_con_existencia(repo) -> int:
    """Cuenta los productos que tienen algo en inventario."""
    return repo.consultar_una(
        'SELECT COUNT(*) AS total FROM v_existencia '
        'WHERE existencia > 0')['total']


def preparar_base(destino: Path) -> None:
    """Crea una base vacía con el esquema del sistema."""
    guion = (RAIZ / 'basedatos' / 'esquema.sql').read_text(encoding='utf-8')
    cnx = sqlite3.connect(destino)
    try:
        cnx.executescript(guion)
        cnx.commit()
    finally:
        cnx.close()


def sembrar_catalogo(repo) -> dict:
    """Da de alta unidades, categorías, proveedores y productos."""
    unidad = repo.listar_unidades()[0]
    ids_categoria = [repo.crear_categoria(nombre, caducidad)
                     for nombre, caducidad in CATEGORIAS]
    ids_proveedor = [repo.crear_proveedor(nombre) for nombre in PROVEEDORES]

    productos = []
    for i, (desc, cat, costo, precio, minima, cad) in enumerate(PRODUCTOS):
        id_producto = repo.crear_producto(
            descripcion=desc,
            id_categoria=ids_categoria[cat],
            id_unidad=unidad['id_unidad'],
            id_proveedor=ids_proveedor[i % len(ids_proveedor)],
            costo_unitario=costo, precio_venta=precio,
            existencia_minima=minima, maneja_caducidad=cad)
        productos.append(id_producto)

    return {'productos': productos, 'proveedores': ids_proveedor,
            'unidad': unidad['id_unidad']}


def main() -> int:
    temporal = Path(tempfile.mkdtemp(prefix='herson_simulacion_'))
    base = temporal / 'herson_simulacion.db'
    os.environ['HERSON_BASE'] = str(base)

    import repositorio as repo
    import servicios as srv
    from servicios import ReglaDeNegocio
    import nota_pdf

    preparar_base(base)

    print('Simulación de la puesta en operación')
    linea('Base levantada desde esquema.sql con catálogo inventado. No se '
          'usa la base del depósito.', sangria='')
    print()

    catalogo = sembrar_catalogo(repo)
    productos = catalogo['productos']
    linea(f'Catálogo sembrado: {len(productos)} productos, '
          f'{len(CATEGORIAS)} categorías, {len(PROVEEDORES)} proveedores.',
          sangria='')

    hoy = date.today()
    dia = [hoy - timedelta(days=d) for d in range(4, -1, -1)]
    notas = []
    incidentes = []

    # ----------------------------------------------------------------
    titulo('Día 1. Recepción de dos facturas')
    # ----------------------------------------------------------------
    caducidad = (hoy + timedelta(days=120)).isoformat()
    renglones = []
    for i, id_producto in enumerate(productos[:8]):
        producto = repo.obtener_producto(id_producto)
        piezas = 20 + i * 5
        renglones.append(srv.preparar_recepcion(
            id_producto=id_producto, piezas_cobradas=piezas,
            piezas_bonificadas=2 if i % 3 == 0 else 0,
            costo_unitario=producto['costo_unitario'], incluye_iva=False,
            numero_lote=f'DEMO-A-{i + 1:02d}' if i < 5 else None,
            fecha_caducidad=caducidad if i < 5 else None))
    factura_a = srv.recibir_factura(renglones, referencia='FACTURA DEMO A')
    linea(f'Factura A: {len(renglones)} renglones, '
          f'{factura_a["piezas"]:g} piezas recibidas.')

    renglones = []
    for i, id_producto in enumerate(productos[8:]):
        producto = repo.obtener_producto(id_producto)
        renglones.append(srv.preparar_recepcion(
            id_producto=id_producto, piezas_cobradas=30 + i * 10,
            costo_unitario=producto['costo_unitario'], incluye_iva=False))
    factura_b = srv.recibir_factura(renglones, referencia='FACTURA DEMO B')
    linea(f'Factura B: {len(renglones)} renglones, '
          f'{factura_b["piezas"]:g} piezas recibidas.')

    linea(f'Inventario tras la recepción: {unidades_totales(repo):,.0f} '
          f'unidades en {productos_con_existencia(repo)} productos.')

    # ----------------------------------------------------------------
    titulo('Día 1 a 5. Ventas de mostrador')
    # ----------------------------------------------------------------
    guion_ventas = [
        # (indices de producto, cantidades, forma de pago, cliente, descuento)
        ([0, 5, 11], [2, 4, 1], 'efectivo', None, 0),
        ([2, 10], [1, 2], 'efectivo', None, 0),
        ([4, 6, 12], [1, 6, 3], 'transferencia', 'Clínica Demo Norte', 50),
        ([1, 7], [3, 1], 'credito', 'Consultorio Demo Centro', 0),
        ([13, 14], [2, 2], 'efectivo', None, 0),
        ([3, 8], [1, 1], 'transferencia', 'Clínica Demo Sur', 0),
        ([9, 11, 12], [2, 2, 5], 'efectivo', None, 20),
        ([0, 1, 2], [1, 1, 1], 'credito', 'Clínica Demo Norte', 0),
        # Un pedido grande de fin de semana, para que algún producto baje
        # de su mínimo y la alerta de reabastecimiento tenga qué reportar.
        # Una alerta que nunca se dispara no queda demostrada.
        ([12, 5], [55, 30], 'efectivo', 'Clínica Demo Sur', 0),
    ]

    for n, (indices, cantidades, forma, cliente, descuento) in enumerate(
            guion_ventas):
        renglones = [srv.preparar_renglon(productos[i], cantidad=c)
                     for i, c in zip(indices, cantidades)]
        avisos = srv.validar_existencia(renglones)
        if avisos:
            incidentes.append(f'venta {n + 1}: {len(avisos)} avisos de '
                              f'existencia')
        venta = srv.registrar_venta(
            renglones, forma_pago=forma, cliente=cliente,
            descuento=descuento,
            observaciones=f'Operación simulada, día {n % 5 + 1}')
        venta['forma_pago'] = forma
        notas.append(venta)

    cobradas = sum(v['total'] for v in notas)
    linea(f'{len(notas)} notas emitidas, {cobradas:,.2f} pesos en total.')
    for forma in ('efectivo', 'transferencia', 'credito'):
        cuantas = [v for v in notas if v['forma_pago'] == forma]
        if cuantas:
            linea(f'{forma}: {len(cuantas)} notas, '
                  f'{sum(v["total"] for v in cuantas):,.2f} pesos.')

    # ----------------------------------------------------------------
    titulo('Día 3. Una nota se cancela')
    # ----------------------------------------------------------------
    cancelada = notas[2]
    antes = unidades_totales(repo)
    srv.cancelar_venta(cancelada['id_venta'],
                       motivo='El cliente devolvió la mercancía completa')
    despues = unidades_totales(repo)
    linea(f'Nota {cancelada["folio"]} cancelada por '
          f'{cancelada["total"]:,.2f} pesos. El inventario sube de '
          f'{antes:,.0f} a {despues:,.0f} unidades y el folio se conserva.')

    # ----------------------------------------------------------------
    titulo('Día 4. Se corrige un error de captura')
    # ----------------------------------------------------------------
    movimientos = repo.historial_movimientos(productos[0], limite=10)
    entrada = [m for m in movimientos if m['tipo'] == 'entrada'][0]
    correccion = srv.corregir_cantidad(
        entrada['id_movimiento'], cantidad_correcta=entrada['cantidad'] - 3,
        motivo='Se capturaron tres piezas de más al recibir la factura')
    linea(f'Movimiento corregido con un ajuste de '
          f'{correccion["diferencia"]:g} piezas. El movimiento original '
          f'conserva sus {entrada["cantidad"]:g} y la corrección queda '
          f'en el historial con su motivo.')

    # ----------------------------------------------------------------
    titulo('Día 5. Conteo físico y cobro de un crédito')
    # ----------------------------------------------------------------
    producto = repo.obtener_producto(productos[6])
    ajuste = repo.registrar_ajuste(
        productos[6], existencia_contada=producto['existencia'] - 2,
        observaciones='Conteo físico de fin de semana')
    linea(f'Conteo físico: diferencia de {ajuste:g} piezas registrada '
          f'como ajuste, no como edición del inventario.')

    pendientes = repo.creditos_pendientes()
    linea(f'Créditos pendientes antes del cobro: {len(pendientes)} notas, '
          f'{sum(c["total"] for c in pendientes):,.2f} pesos.')
    if pendientes:
        repo.marcar_credito_pagado(pendientes[0]['id_venta'])
        quedan = repo.creditos_pendientes()
        linea(f'Cobrado el folio {pendientes[0]["folio"]}. Quedan '
              f'{len(quedan)} notas por cobrar.')

    # ----------------------------------------------------------------
    titulo('Cierre. Lo que el sistema reporta al dueño')
    # ----------------------------------------------------------------
    resumen = repo.resumen_inventario()
    linea(f'Catálogo: {resumen["productos_activos"]} productos, '
          f'{unidades_totales(repo):,.0f} unidades en existencia.')
    linea(f'Por reabastecer: {resumen["por_reabastecer"]} de '
          f'{resumen["productos_activos"]} productos. Agotados: '
          f'{resumen["agotados"]}.')
    linea(f'Lotes próximos a caducar: {resumen["por_caducar"]}.')
    linea(f'Valor del inventario a costo: '
          f'{resumen["valor_inventario"]:,.2f} pesos.')

    vigentes = [v for v in notas if v['id_venta'] != cancelada['id_venta']]
    linea(f'Ventas vigentes: {len(vigentes)} notas, '
          f'{sum(v["total"] for v in vigentes):,.2f} pesos. La nota '
          f'cancelada no cuenta como ingreso.')

    # ----------------------------------------------------------------
    titulo('Notas impresas')
    # ----------------------------------------------------------------
    emitidas = 0
    for venta in vigentes[:3]:
        documento = nota_pdf.generar(venta['id_venta'])
        destino = temporal / nota_pdf.nombre_de_archivo(venta['folio'])
        destino.write_bytes(documento)
        if documento[:4] == b'%PDF' and len(documento) > 0:
            emitidas += 1
    linea(f'{emitidas} notas generadas en PDF a partir de folios reales '
          f'de la simulación.')

    # ----------------------------------------------------------------
    titulo('Verificación final de la base')
    # ----------------------------------------------------------------
    cnx = sqlite3.connect(base)
    try:
        rotas = len(cnx.execute('PRAGMA foreign_key_check').fetchall())
        integridad = cnx.execute('PRAGMA integrity_check').fetchone()[0]
        # El importe del renglón ya trae el descuento restado, y una
        # nota cancelada conserva su total y su detalle, así que la
        # comprobación aplica igual a las canceladas.
        descuadres = cnx.execute("""
            SELECT COUNT(*) FROM (
                SELECT v.id_venta
                FROM venta v JOIN venta_detalle d ON d.id_venta = v.id_venta
                GROUP BY v.id_venta
                HAVING ABS(v.total - ROUND(SUM(d.importe), 2)) > 0.011
            )""").fetchone()[0]
    finally:
        cnx.close()

    linea(f'Referencias rotas: {rotas}. Integridad: {integridad}. '
          f'Notas descuadradas: {descuadres}.')

    print()
    problemas = rotas + descuadres + (0 if integridad == 'ok' else 1)
    if incidentes:
        print('Observaciones durante la simulación')
        for texto in incidentes:
            linea(texto)
        print()

    if problemas:
        print(f'RESULTADO: la simulación terminó con {problemas} problemas')
        return 1

    print('RESULTADO: la operación simulada se completó sin problemas')
    linea(f'{len(notas)} notas, 1 cancelación, 1 corrección de captura, '
          f'1 conteo físico, 1 crédito cobrado, 2 facturas recibidas.',
          sangria='')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
