import os, time, requests
import ee, duckdb
import pandas as pd
from datetime import timedelta

# ---------- CONFIGURACIÓN ----------
MI_PROYECTO = 'forward-aura-491020-a0'
RAIZ = '/home/saul/ModeladoIncendiosForestales'                 # ajusta a tu carpeta nueva
DB_PATH = os.path.join(RAIZ, '2-BaseDeDatos', 'BaseDeDatos_Modelado.db')   # la base nueva
IMG_DIR = os.path.join(RAIZ, '1-DatosCrudos', 'gee_tif')
os.makedirs(IMG_DIR, exist_ok=True)

PIXELES, VENTANA, MAX_NUBES = 128, 30, 30
BANDAS = ['B4', 'B3', 'B2', 'B8', 'B11']
LIMITE_PRUEBA = None         # pon None para procesar todos

# ---------- GEE ----------
try:
    ee.Initialize(project=MI_PROYECTO)
except Exception:
    ee.Authenticate()
    ee.Initialize(project=MI_PROYECTO)

# ---------- BASE DE DATOS ----------
if not os.path.exists(DB_PATH):
    raise FileNotFoundError(f'No existe la base: {DB_PATH}')
con = duckdb.connect(DB_PATH)

con.execute("""
    CREATE TABLE IF NOT EXISTS imagenes (
        id_clave_inc VARCHAR PRIMARY KEY,
        ruta_archivo VARCHAR,
        fecha_escena DATE,
        pct_nubes    FLOAT,
        valida       BOOLEAN
    )""")

sql = """
    SELECT id_clave_inc, latitud, longitud, fecha_inicio
    FROM incendios
    WHERE id_clave_inc NOT IN (SELECT id_clave_inc FROM imagenes)"""
sql += " ORDER BY hash(id_clave_inc)" if LIMITE_PRUEBA else " ORDER BY fecha_inicio"
if LIMITE_PRUEBA:
    sql += f" LIMIT {int(LIMITE_PRUEBA)}"
pendientes = con.execute(sql).df()
pendientes['fecha_inicio'] = pd.to_datetime(pendientes['fecha_inicio'])
print(f'Incendios pendientes: {len(pendientes)}')

def es_tiff(b: bytes) -> bool:
    return b[:4] in (b'II*\x00', b'MM\x00*')

def sin_imagen(id_inc):
    con.execute("""INSERT INTO imagenes
                   (id_clave_inc, ruta_archivo, fecha_escena, pct_nubes, valida)
                   VALUES (?, NULL, NULL, NULL, FALSE)""", [id_inc])

# ---------- DESCARGA ----------
try:
    for _, inc in pendientes.iterrows():
        id_inc = inc['id_clave_inc']
        fin = inc['fecha_inicio']
        ini = fin - timedelta(days=VENTANA)   # filterDate excluye 'fin': solo imágenes ANTERIORES al incendio

        for intento in range(1, 6):
            try:
                punto = ee.Geometry.Point([float(inc['longitud']), float(inc['latitud'])])
                area = punto.buffer(PIXELES * 10 / 2).bounds()   # 10 m por píxel

                col = (ee.ImageCollection('COPERNICUS/S2_HARMONIZED')
                       .filterBounds(punto)
                       .filterDate(ini.strftime('%Y-%m-%d'), fin.strftime('%Y-%m-%d'))
                       .filter(ee.Filter.lt('CLOUDY_PIXEL_PERCENTAGE', MAX_NUBES)))

                if col.size().getInfo() == 0:
                    sin_imagen(id_inc)
                    print(f'[SIN IMAGEN] {id_inc}')
                    break

                img = col.sort('system:time_start', False).first()    # la más reciente
                props = img.toDictionary(
                    ['system:time_start', 'CLOUDY_PIXEL_PERCENTAGE']).getInfo()
                fecha_esc = pd.to_datetime(props['system:time_start'], unit='ms').date()
                nubes = float(props['CLOUDY_PIXEL_PERCENTAGE'])

                url = img.select(BANDAS).toFloat().getDownloadURL({
                    'region': area,
                    'dimensions': f'{PIXELES}x{PIXELES}',
                    'format': 'GEO_TIFF',
                    'crs': 'EPSG:4326'})
                r = requests.get(url, timeout=120)
                r.raise_for_status()
                if not es_tiff(r.content):
                    raise ValueError('La respuesta no es un TIFF válido')

                ruta = os.path.join(IMG_DIR, f'{id_inc}.tif')
                with open(ruta, 'wb') as f:
                    f.write(r.content)

                con.execute("""INSERT INTO imagenes
                               (id_clave_inc, ruta_archivo, fecha_escena, pct_nubes, valida)
                               VALUES (?, ?, ?, ?, TRUE)""",
                            [id_inc, ruta, fecha_esc, nubes])
                print(f'[ÉXITO] {id_inc} | escena {fecha_esc} | nubes {nubes:.0f}%')
                time.sleep(0.5)
                break

            except Exception as e:
                print(f'[ERROR] {id_inc} intento {intento}/5: {str(e)[:80]}')
                time.sleep(5)
        else:
            print(f'[ABORTADO] {id_inc}: 5 intentos fallidos (se reintentará en la próxima corrida)')
finally:
    con.close()
    print('Conexión cerrada.')