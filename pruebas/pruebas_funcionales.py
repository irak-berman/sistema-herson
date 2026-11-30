# -*- coding: utf-8 -*-
"""
Pruebas funcionales del sistema del Depósito Dental HERSON.

Actividad 5 del cronograma. Recorren el sistema como lo usaría el
depósito en un día de trabajo, sobre la base ya cargada con el catálogo
real, y comprueban que cada operación deje la base en el estado que
debe.

No son pruebas unitarias de funciones sueltas. Cada caso corresponde a
algo que el personal hace en el mostrador, porque lo que interesa saber
no es si una función devuelve lo esperado, sino si el negocio puede
operar sin que el inventario se desacomode.

Trabajan sobre una copia temporal de la base, de modo que no alteran la
base en uso.

Uso desde la carpeta del proyecto, con el entorno activado.

    python pruebas/pruebas_funcionales.py

Autor: Irak Berman Gutiérrez
Estadía profesional, Ingeniería en Sistemas Computacionales, UVEG
"""
from __future__ import annotations

import os
import sqlite3
import sys
import tempfile
import textwrap
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / 'src'))

BASE_REAL = RAIZ / 'basedatos' / 'herson.db'


# La salida de esta corrida es la evidencia que se entrega, y se copia
# desde la consola. Si un renglon se pasa del ancho de la ventana, la
# terminal lo corta y al pegarlo se pierde el espacio justo donde cortó,
# de modo que dos palabras aparecen unidas. Por eso el texto se acomoda
# aquí a un ancho fijo en lugar de dejar que lo acomode la terminal.
ANCHO = 72
SANGRIA = ' ' * 9


def _renglon(etiqueta: str, texto: str) -> None:
    """Imprime una etiqueta y su texto acomodado a un ancho fijo."""
    lineas = textwrap.wrap(f'{etiqueta}: {texto}', width=ANCHO) or [etiqueta]
    print(f'{SANGRIA}{lineas[0]}')
    for linea in lineas[1:]:
        print(f'{SANGRIA}  {linea}')


@dataclass
class Caso:
    """Un caso de prueba con lo esperado y lo obtenido."""
    numero: str
    nombre: str
    esperado: str
    obtenido: str = ''
    correcto: bool = True
    incidencia: str = ''


@dataclass
class Corrida:
    casos: list = field(default_factory=list)

    def registrar(self, numero, nombre, esperado, obtenido, correcto,
                  incidencia=''):
        caso = Caso(numero, nombre, esperado, str(obtenido), correcto,
                    incidencia)
        self.casos.append(caso)
        marca = 'ok   ' if correcto else 'FALLA'
        print(f'  {marca} {numero}  {nombre}')
        _renglon('esperado', esperado)
        _renglon('obtenido', obtenido)
        if incidencia:
            _renglon('incidencia', incidencia)
        return caso


def preparar_base(temporal: Path) -> Path:
    """Copia la base en uso a una ubicación temporal."""
    if not BASE_REAL.exists():
        raise SystemExit(
            f'No existe {BASE_REAL}. Crea la base y carga el catálogo '
            f'antes de correr las pruebas.')
    copia = temporal / 'herson.db'
    origen = sqlite3.connect(f'file:{BASE_REAL}?mode=ro', uri=True)
    try:
        destino = sqlite3.connect(copia)
        try:
            origen.backup(destino)
            destino.execute('PRAGMA journal_mode = DELETE')
        finally:
            destino.close()
    finally:
        origen.close()
    return copia


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        temporal = Path(tmp)
        copia = preparar_base(temporal)

        # El sistema lee HERSON_BASE para saber contra qué base
        # trabajar. Se apunta a la copia, de modo que ninguna prueba
        # pueda tocar la base en uso del depósito.
        os.environ['HERSON_BASE'] = str(copia)

        import conexion

        import repositorio as repo
        import servicios as srv
        from servicios import ReglaDeNegocio

        corrida = Corrida()
        print('Pruebas funcionales del sistema')
        print(f'Base de trabajo: copia de {BASE_REAL.name}')
        print()

        # ----------------------------------------------------------
        print('Bloque 1. Catálogo')
        # ----------------------------------------------------------
        categoria = repo.listar_categorias()[0]
        unidad = repo.listar_unidades()[0]

        def cuantos_productos() -> int:
            cnx = conexion.abrir_conexion()
            try:
                return cnx.execute(
                    'SELECT COUNT(*) FROM producto').fetchone()[0]
            finally:
                cnx.close()

        antes = cuantos_productos()
        id_nuevo = repo.crear_producto(
            descripcion='Producto de prueba funcional',
            id_categoria=categoria['id_categoria'],
            id_unidad=unidad['id_unidad'],
            costo_unitario=10.0, precio_venta=25.0,
            existencia_minima=5)
        nuevo = repo.obtener_producto(id_nuevo)
        corrida.registrar(
            'CAT-01', 'Alta de producto con clave interna automática',
            'se crea el producto y el sistema le asigna una clave HER-NNNN',
            f'clave {nuevo["clave_interna"]}, '
            f'{cuantos_productos():,} productos en catálogo',
            nuevo['clave_interna'].startswith('HER-')
            and cuantos_productos() == antes + 1)

        encontrados = repo.buscar_productos(texto='prueba funcional')
        corrida.registrar(
            'CAT-02', 'Búsqueda por texto en la descripción',
            'la búsqueda devuelve el producto recién dado de alta',
            f'{len(encontrados)} resultados',
            any(p['id_producto'] == id_nuevo for p in encontrados))

        repo.actualizar_producto(id_nuevo, precio_venta=30.0,
                                 motivo='prueba funcional',
                                 usuario='pruebas')
        historial = repo.historial_de_precio(id_nuevo)
        corrida.registrar(
            'CAT-03', 'Un cambio de precio queda registrado con su autor',
            'el historial guarda el valor anterior, el nuevo y quién lo hizo',
            f'{len(historial)} registros, '
            f'de {historial[0]["valor_anterior"] if historial else "?"} '
            f'a {historial[0]["valor_nuevo"] if historial else "?"}',
            len(historial) == 1
            and abs(historial[0]['valor_anterior'] - 25.0) < 0.01
            and abs(historial[0]['valor_nuevo'] - 30.0) < 0.01)

        # ----------------------------------------------------------
        print()
        print('Bloque 2. Recepción de mercancía')
        # ----------------------------------------------------------
        caducidad = (date.today() + timedelta(days=90)).isoformat()
        renglon = srv.preparar_recepcion(
            id_producto=id_nuevo, piezas_cobradas=100, piezas_bonificadas=20,
            importe=1392.0, incluye_iva=True,
            numero_lote='LOTE-PRUEBA', fecha_caducidad=caducidad)
        corrida.registrar(
            'REC-01', 'Las piezas bonificadas abaratan el costo por pieza',
            'el costo se reparte entre las 120 recibidas, no entre las 100 '
            'cobradas',
            f'entran {renglon["recibidas"]:g} piezas a '
            f'{renglon["costo_unitario"]:.4f} cada una',
            abs(renglon["recibidas"] - 120) < 1e-6
            and abs(renglon['costo_unitario'] - 1392.0 / 120) < 0.01)

        srv.recibir_factura([renglon], referencia='F-PRUEBA')
        producto = repo.obtener_producto(id_nuevo)
        corrida.registrar(
            'REC-02', 'La recepción incrementa la existencia',
            'la existencia pasa de 0 a 120',
            f'existencia {producto["existencia"]:g}',
            abs(producto['existencia'] - 120) < 1e-6)

        lotes = repo.listar_lotes(id_nuevo)
        corrida.registrar(
            'REC-03', 'El lote y su caducidad quedan ligados a la entrada',
            f'existe un lote LOTE-PRUEBA que caduca el {caducidad}',
            f'{len(lotes)} lotes, '
            f'{lotes[0]["numero_lote"] if lotes else "ninguno"} '
            f'caduca {lotes[0]["fecha_caducidad"] if lotes else "?"}',
            len(lotes) == 1 and lotes[0]['numero_lote'] == 'LOTE-PRUEBA')

        # ----------------------------------------------------------
        print()
        print('Bloque 3. Venta en mostrador')
        # ----------------------------------------------------------
        r1 = srv.preparar_renglon(id_nuevo, cantidad=10)
        venta = srv.registrar_venta([r1], forma_pago='efectivo',
                                    cliente='Cliente de prueba')
        producto = repo.obtener_producto(id_nuevo)
        corrida.registrar(
            'VTA-01', 'Una venta descuenta del inventario',
            'la existencia baja de 120 a 110 y la nota cobra 300',
            f'existencia {producto["existencia"]:g}, '
            f'total {venta["total"]:.2f}, folio {venta["folio"]}',
            abs(producto['existencia'] - 110) < 1e-6
            and abs(venta['total'] - 300.0) < 0.01)

        r2 = srv.preparar_renglon(id_nuevo, cantidad=10, descuento=50.0)
        venta2 = srv.registrar_venta([r2], forma_pago='efectivo')
        detalle = repo.detalle_de_venta(venta2['id_venta'])
        corrida.registrar(
            'VTA-02', 'El descuento se registra aparte del precio',
            'la nota cobra 250 y conserva el importe sin rebajar de 300',
            f'total {venta2["total"]:.2f}, '
            f'importe bruto {detalle[0]["importe_bruto"]:.2f}, '
            f'descuento {detalle[0]["descuento"]:.2f}',
            abs(venta2['total'] - 250.0) < 0.01
            and abs(detalle[0]['importe_bruto'] - 300.0) < 0.01)

        existencia_antes = repo.obtener_producto(id_nuevo)['existencia']
        avisos = srv.validar_existencia(
            [srv.preparar_renglon(id_nuevo, cantidad=existencia_antes + 50)])
        corrida.registrar(
            'VTA-03', 'El sistema avisa si se vende más de lo que hay',
            'se genera un aviso al pedir más que la existencia',
            f'{len(avisos)} avisos: {avisos[0] if avisos else "ninguno"}',
            len(avisos) == 1)

        try:
            srv.preparar_renglon(id_nuevo, cantidad=0)
            paso = False
            obtenido = 'se aceptó una cantidad de cero'
        except ReglaDeNegocio as error:
            paso = True
            obtenido = f'rechazado: {error}'
        corrida.registrar(
            'VTA-04', 'Una cantidad de cero o negativa se rechaza',
            'el sistema impide armar un renglón sin cantidad',
            obtenido, paso)

        # El intento se hace contra un producto que la propia prueba crea,
        # no contra uno del catálogo del depósito. Si se tomara uno real,
        # el mensaje de rechazo traería su descripción y esa descripción
        # terminaría impresa en la evidencia que se entrega, que no puede
        # llevar datos del cliente. El conteo sí es del catálogo real,
        # porque una cifra agregada no identifica a ningún producto.
        cnx = conexion.abrir_conexion()
        try:
            cuantos_sin_precio = cnx.execute(
                'SELECT COUNT(*) FROM producto '
                'WHERE precio_venta = 0').fetchone()[0]
        finally:
            cnx.close()

        id_sin_precio = repo.crear_producto(
            descripcion='Producto de prueba sin precio',
            id_categoria=categoria['id_categoria'],
            id_unidad=unidad['id_unidad'],
            costo_unitario=10.0, precio_venta=0.0,
            existencia_minima=1)
        try:
            srv.preparar_renglon(id_sin_precio, cantidad=5)
            paso = False
            obtenido = ('se registró la venta de 5 piezas en 0 pesos '
                        'sin avisar')
        except ReglaDeNegocio as error:
            paso = True
            obtenido = f'rechazado: {error}'
        corrida.registrar(
            'VTA-05', 'Un producto sin precio no se puede vender',
            f'el sistema lo rechaza; en el catálogo cargado hay '
            f'{cuantos_sin_precio} productos en esa condición',
            obtenido, paso)

        # ----------------------------------------------------------
        print()
        print('Bloque 4. Cancelación')
        # ----------------------------------------------------------
        existencia_antes = repo.obtener_producto(id_nuevo)['existencia']
        srv.cancelar_venta(venta2['id_venta'], motivo='prueba funcional')
        producto = repo.obtener_producto(id_nuevo)
        corrida.registrar(
            'CAN-01', 'Cancelar una nota devuelve la mercancía',
            f'la existencia sube de {existencia_antes:g} a '
            f'{existencia_antes + 10:g}',
            f'existencia {producto["existencia"]:g}',
            abs(producto['existencia'] - (existencia_antes + 10)) < 1e-6)

        cnx = conexion.abrir_conexion()
        try:
            en_vista = cnx.execute(
                'SELECT COUNT(*) FROM v_ventas_plano WHERE id_venta = ?',
                (venta2['id_venta'],)).fetchone()[0]
        finally:
            cnx.close()
        corrida.registrar(
            'CAN-02', 'Una nota cancelada no cuenta como ingreso',
            'la venta cancelada no aparece en la vista que alimenta el '
            'tablero',
            f'{en_vista} renglones en v_ventas_plano',
            en_vista == 0)

        # ----------------------------------------------------------
        print()
        print('Bloque 5. Corrección de errores de captura')
        # ----------------------------------------------------------
        movimientos = repo.movimientos_recientes(limite=50)
        entrada = next(m for m in movimientos
                       if m['tipo'] == 'entrada'
                       and m['id_producto'] == id_nuevo)
        antes_mov = len(movimientos)
        existencia_antes = repo.obtener_producto(id_nuevo)['existencia']

        srv.corregir_cantidad(entrada['id_movimiento'], 110,
                              motivo='prueba funcional')
        producto = repo.obtener_producto(id_nuevo)
        original = repo.obtener_movimiento(entrada['id_movimiento'])
        corrida.registrar(
            'COR-01', 'Corregir una cantidad no borra el movimiento original',
            'el movimiento original conserva sus 120 piezas y se genera un '
            'ajuste de menos 10',
            f'original {original["cantidad"]:g}, '
            f'existencia {producto["existencia"]:g}, '
            f'{len(repo.movimientos_recientes(limite=50))} movimientos',
            abs(original['cantidad'] - 120) < 1e-6
            and abs(producto['existencia'] - (existencia_antes - 10)) < 1e-6)

        # ----------------------------------------------------------
        print()
        print('Bloque 6. Invariantes del modelo')
        # ----------------------------------------------------------
        cnx = conexion.abrir_conexion()
        try:
            descuadres = cnx.execute("""
                SELECT COUNT(*) FROM (
                    SELECT v.id_venta
                    FROM venta v JOIN venta_detalle d ON d.id_venta = v.id_venta
                    GROUP BY v.id_venta
                    HAVING ABS(v.total - ROUND(SUM(d.importe), 2)) > 0.011
                )""").fetchone()[0]
            rotas = len(cnx.execute('PRAGMA foreign_key_check').fetchall())
            integridad = cnx.execute(
                'PRAGMA integrity_check').fetchone()[0]
        finally:
            cnx.close()

        corrida.registrar(
            'INV-01', 'El total de cada nota concuerda con sus renglones',
            'ninguna nota tiene un total distinto a la suma de su detalle',
            f'{descuadres} notas descuadradas', descuadres == 0)
        corrida.registrar(
            'INV-02', 'No hay referencias rotas ni corrupción en la base',
            'la comprobación de llaves foráneas y la de integridad pasan',
            f'{rotas} referencias rotas, integridad {integridad}',
            rotas == 0 and integridad == 'ok')

        # ----------------------------------------------------------
        print()
        print('Bloque 7. Alertas')
        # ----------------------------------------------------------
        cnx = conexion.abrir_conexion()
        try:
            por_caducar = cnx.execute(
                'SELECT COUNT(*) FROM v_caducidad_proxima').fetchone()[0]
            por_reabastecer = cnx.execute(
                'SELECT COUNT(*) FROM v_por_reabastecer').fetchone()[0]
        finally:
            cnx.close()

        corrida.registrar(
            'ALE-01', 'El lote próximo a caducar aparece en la alerta',
            'el lote de prueba, que caduca en 90 días, se reporta',
            f'{por_caducar} lotes por caducar', por_caducar >= 1)
        cnx = conexion.abrir_conexion()
        try:
            nunca_manejados = cnx.execute("""
                SELECT COUNT(*) FROM v_por_reabastecer v
                WHERE NOT EXISTS (SELECT 1 FROM movimiento m
                                  WHERE m.id_producto = v.id_producto)
            """).fetchone()[0]
            catalogo = cnx.execute(
                'SELECT COUNT(*) FROM producto').fetchone()[0]
        finally:
            cnx.close()

        corrida.registrar(
            'ALE-02', 'La alerta de reabastecimiento es legible',
            'reporta bastante menos de la mitad del catálogo, de lo '
            'contrario nadie la lee',
            f'{por_reabastecer:,} de {catalogo:,} productos, '
            f'{por_reabastecer / catalogo:.0%}',
            por_reabastecer < catalogo * 0.35)

        corrida.registrar(
            'ALE-03', 'La alerta excluye lo que nunca se ha manejado',
            'un producto que la carga trajo en cero y nunca se ha recibido '
            'no es un producto por reabastecer',
            f'{nunca_manejados} productos sin movimiento en la alerta',
            nunca_manejados == 0)

        # ----------------------------------------------------------
        print()
        print('Bloque 8. Nota de venta')
        # ----------------------------------------------------------
        try:
            import nota_pdf
            documento = nota_pdf.generar(venta['id_venta'])
            corrida.registrar(
                'NOT-01', 'La nota de venta se genera en PDF',
                'se produce un archivo PDF con contenido',
                f'{len(documento):,} bytes, '
                f'encabezado {documento[:4]!r}',
                len(documento) > 1000 and documento[:4] == b'%PDF')
        except Exception as error:
            corrida.registrar(
                'NOT-01', 'La nota de venta se genera en PDF',
                'se produce un archivo PDF con contenido',
                f'error: {type(error).__name__}: {error}', False,
                'La generación de la nota falla')

        # ----------------------------------------------------------
        print()
        correctos = sum(1 for c in corrida.casos if c.correcto)
        print(f'RESULTADO: {correctos} de {len(corrida.casos)} casos '
              f'correctos')
        fallas = [c for c in corrida.casos if not c.correcto]
        if fallas:
            print()
            print('Casos con incidencia:')
            for c in fallas:
                print(f'  {c.numero}  {c.nombre}')
                print(f'        {c.obtenido}')
        return 0 if not fallas else 1


if __name__ == '__main__':
    raise SystemExit(main())
