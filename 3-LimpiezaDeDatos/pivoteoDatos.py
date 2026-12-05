"""
Construye el dataset maestro (una fila por incendio) SIN modificar la base de datos.
Solo transformaciones deterministas (no aprenden de los datos):
  imputacion, escalado y PCA se hacen despues, dentro del Pipeline, solo con train.
"""
import os
import numpy as np
import pandas as pd
import duckdb
import rasterio

# ---------- CONFIGURACION ----------
RAIZ = '/home/saul/ModeladoIncendiosForestales'
DB = os.path.join(RAIZ, '2-BaseDeDatos', 'BaseDeDatos_Modelado.db')
SALIDAS = os.path.join(RAIZ, '3-LimpiezaDeDatos', 'salidas')
os.makedirs(SALIDAS, exist_ok=True)

UMBRAL_INVALIDO = 0.50   # fraccion de pixeles -inf/NaN para marcar recorte vacio
UMBRAL_BRILLO = 0.30     # fraccion de pixeles con B2 > 3000 para marcar nube local
BRILLO_B2 = 3000         # reflectancia (0-10000)
ANIO_TEST = 2025         # test = ultimo año; train = anteriores

con = duckdb.connect(DB, read_only=True)   # solo lectura: la base no se toca


# ---------- 1. CALIDAD DE IMAGENES ----------
def calidad(ruta):
    """Devuelve metricas de calidad del recorte y el motivo de invalidez (o None)."""
    try:
        with rasterio.open(ruta) as r:
            a = r.read().astype('float32')
    except Exception:
        return dict(pct_invalido=1.0, pct_brillo=np.nan, std=np.nan,
                    motivo_invalida='archivo_ilegible')

    invalido = ~np.isfinite(a)
    pct_inv = float(invalido.any(axis=0).mean())
    if pct_inv >= 1.0:
        return dict(pct_invalido=1.0, pct_brillo=np.nan, std=np.nan,
                    motivo_invalida='vacio_inf')

    a = np.where(np.isfinite(a), a, np.nan)
    pct_brillo = float(np.nanmean(a[2] > BRILLO_B2))      # banda 3 = B2 (azul)
    std = float(np.nanstd(a))

    motivo = None
    if pct_inv > UMBRAL_INVALIDO:
        motivo = 'vacio_inf'
    elif pct_brillo > UMBRAL_BRILLO:
        motivo = 'nube_local'
    return dict(pct_invalido=pct_inv, pct_brillo=pct_brillo, std=std,
                motivo_invalida=motivo)


imagenes = con.execute("""
    SELECT id_clave_inc, ruta_archivo, fecha_escena, pct_nubes, valida
    FROM imagenes""").df()

filas = []
for _, f in imagenes.iterrows():
    if f['valida'] and isinstance(f['ruta_archivo'], str):
        filas.append({'id_clave_inc': f['id_clave_inc'], **calidad(f['ruta_archivo'])})
    else:
        filas.append({'id_clave_inc': f['id_clave_inc'], 'pct_invalido': np.nan,
                      'pct_brillo': np.nan, 'std': np.nan,
                      'motivo_invalida': 'sin_escena'})
cal = pd.DataFrame(filas)
cal['img_valida'] = cal['motivo_invalida'].isna()
cal.to_parquet(os.path.join(SALIDAS, 'calidad_imagenes.parquet'))
print('Calidad de imagenes:')
print(cal['motivo_invalida'].fillna('valida').value_counts(), '\n')


# ---------- 2. PIVOTEO DEL CLIMA + UNION (lectura con SQL) ----------
master = con.execute("""
WITH clima AS (
    SELECT id_clave_inc,
        MAX(resultado_numerico) FILTER (WHERE id_variable='T2M')         AS t2m_max,
        MIN(resultado_numerico) FILTER (WHERE id_variable='RH2M')        AS rh2m_min,
        MAX(resultado_numerico) FILTER (WHERE id_variable='WS50M')       AS ws50m_max,
        SUM(resultado_numerico) FILTER (WHERE id_variable='PRECTOTCORR') AS prec_sum,
        MAX(resultado_numerico) FILTER (WHERE id_variable='TSOIL6')      AS tsoil6_max,
        MEDIAN(resultado_numerico) FILTER (WHERE id_variable='EVPTRNS')  AS evptrns_med,
        MIN(resultado_numerico) FILTER (WHERE id_variable='GWETTOP')     AS gwettop_min,
        MAX(resultado_numerico) FILTER (WHERE id_variable='NDVI')        AS ndvi,
        MAX(resultado_numerico) FILTER (WHERE id_variable='NDMI')        AS ndmi
    FROM climatologia GROUP BY id_clave_inc
),
pob AS (
    SELECT id_cvegeo, anio, SUM(pob_total) AS poblacion_total
    FROM demografia GROUP BY id_cvegeo, anio
)
SELECT i.id_clave_inc, i.id_cvegeo, i.fecha_inicio, i.anio,
       month(i.fecha_inicio) AS mes,
       i.latitud, i.longitud,
       c.t2m_max, c.rh2m_min, c.ws50m_max, c.prec_sum, c.tsoil6_max,
       c.evptrns_med, c.gwettop_min, c.ndvi, c.ndmi,
       p.poblacion_total,
       d.tamanio,
       COALESCE(d.hojarasca,0)+COALESCE(d.arbustivo,0)+COALESCE(d.herbaceo,0)
         +COALESCE(d.arbolado_adulto,0)+COALESCE(d.renuevo,0) AS total_hectareas
FROM incendios i
LEFT JOIN clima c USING (id_clave_inc)
LEFT JOIN pob p ON p.id_cvegeo = i.id_cvegeo AND p.anio = i.anio
LEFT JOIN danos d USING (id_clave_inc)
""").df()

# verificacion de fuga temporal (clima posterior o del dia del incendio)
fuga = con.execute("""
    SELECT COUNT(*) FROM climatologia c JOIN incendios i USING (id_clave_inc)
    WHERE c.fecha_de_observacion >= i.fecha_inicio""").fetchone()[0]
con.close()


# ---------- 3. CORRECCIONES (reglas del reporte) ----------
# Daños: '06 a 10 Hectareas' -> '6 a 10 Hectareas' (solo ceros a la izquierda)
antes = (master['tamanio'].str.match(r'^0\d')).sum()
master['tamanio'] = master['tamanio'].str.replace(r'^0(\d)', r'\1', regex=True)
print(f'Etiquetas de tamaño estandarizadas: {antes}')

# Transformaciones fijas (no aprenden de los datos)
master['y_log'] = np.log1p(master['total_hectareas'])
master['pob_log'] = np.log1p(master['poblacion_total'])

# Validez de la imagen (se conserva la fila; la ablacion usa solo img_valida=True)
master = master.merge(cal[['id_clave_inc', 'img_valida', 'motivo_invalida']],
                      on='id_clave_inc', how='left')
master['img_valida'] = master['img_valida'].fillna(False)

# Marca del split temporal. 'anio' NO se usa como predictor.
master['particion'] = np.where(master['anio'] < ANIO_TEST, 'train', 'test')


# ---------- 4. VALIDACIONES ----------
assert len(master) == 3807, f'Se esperaban 3807 incendios y hay {len(master)}'
assert master['id_clave_inc'].is_unique, 'Hay ids duplicados'
assert fuga == 0, f'Hay {fuga} observaciones de clima del dia del incendio o posteriores'
assert (master['total_hectareas'] >= 0).all(), 'Hectareas negativas'

print('\nParticion:')
print(master['particion'].value_counts())
print('\nNulos por columna (se imputaran en el Pipeline, solo con train):')
print(master.isna().sum()[lambda s: s > 0])

# ---------- 5. SALIDA ----------
# Completo: los 3807 incendios con su marca de validez (evidencia, no se modela con el)
ruta_comp = os.path.join(SALIDAS, 'master_completo.parquet')
master.to_parquet(ruta_comp)

# Limpio: solo incendios con imagen valida (este es el dataset de modelado).
# La base de datos NO se modifica: la basura sigue ahi, registrada en calidad_imagenes.parquet.
limpio = master[master['img_valida']].drop(columns=['img_valida', 'motivo_invalida']).reset_index(drop=True)
ruta_limpio = os.path.join(SALIDAS, 'master.parquet')
limpio.to_parquet(ruta_limpio)

print(f'\nCompleto : {len(master)} filas  -> {ruta_comp}')
print(f'Limpio   : {len(limpio)} filas  -> {ruta_limpio}')
print(f'Excluidos por imagen invalida: {len(master) - len(limpio)}')
print('\nParticion del dataset limpio:')
print(limpio['particion'].value_counts())
if len(limpio) < 3000:
    print('\nAVISO: quedaron menos de 3000 filas. Considera relajar UMBRAL_BRILLO '
          'o ampliar la ventana de imagenes.')