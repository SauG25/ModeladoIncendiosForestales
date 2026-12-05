ATTACH '/home/saul/Metodologia/IncendiosForestales/data/BaseDeDatos_Raw.db'     AS sucia  (READ_ONLY);
ATTACH '/home/saul/Metodologia/IncendiosForestales/data/BaseDeDatos_Working.db' AS limpia (READ_ONLY);

INSERT INTO diccionario
SELECT id_variable, fuente, nombre_completo, unidad_de_medida
FROM limpia.diccionario
WHERE id_variable IN ('T2M','TSOIL6','RH2M','GWETTOP','WS50M',
                      'PRECTOTCORR','EVPTRNS','NDVI','NDMI');

INSERT INTO incendios
SELECT id_clave_inc, id_cvegeo, latitud, longitud, fecha_inicio, anio
FROM limpia.incendios
WHERE latitud IS NOT NULL AND longitud IS NOT NULL
  AND anio BETWEEN 2022 AND 2025;

INSERT INTO demografia
SELECT id_cvegeo, anio, sexo, pob_total
FROM limpia.demografia
WHERE anio BETWEEN 2022 AND 2025
  AND id_cvegeo IN (SELECT DISTINCT id_cvegeo FROM incendios);

INSERT INTO danos
SELECT id_clave_inc, hojarasca, arbustivo, herbaceo,
       arbolado_adulto, renuevo, tamanio
FROM sucia.danos
WHERE id_clave_inc IN (SELECT id_clave_inc FROM incendios);

INSERT INTO climatologia (id_variable, id_clave_inc, fecha_de_observacion, resultado_numerico)
SELECT c.id_variable, c.id_clave_inc, c.fecha_de_observacion, c.resultado_numerico
FROM sucia.climatologia c
JOIN incendios i ON i.id_clave_inc = c.id_clave_inc
WHERE c.id_variable IN (SELECT id_variable FROM diccionario)
  AND (c.id_variable IN ('NDVI','NDMI')
       OR (c.fecha_de_observacion <  i.fecha_inicio
       AND c.fecha_de_observacion >= i.fecha_inicio - INTERVAL 7 DAY));

DETACH sucia; DETACH limpia;

CREATE VIEW v_objetivo AS
SELECT id_clave_inc,
       COALESCE(hojarasca,0)+COALESCE(arbustivo,0)+COALESCE(herbaceo,0)
       +COALESCE(arbolado_adulto,0)+COALESCE(renuevo,0) AS total_hectareas
FROM danos;