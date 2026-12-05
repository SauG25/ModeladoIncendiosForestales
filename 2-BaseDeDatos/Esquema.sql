CREATE SEQUENCE IF NOT EXISTS seq_registro;

CREATE TABLE diccionario (
    id_variable      VARCHAR PRIMARY KEY,
    fuente           VARCHAR NOT NULL,
    nombre_completo  VARCHAR NOT NULL,
    unidad_de_medida VARCHAR
);

CREATE TABLE incendios (
    id_clave_inc VARCHAR PRIMARY KEY,
    id_cvegeo    VARCHAR NOT NULL,
    latitud      FLOAT NOT NULL,
    longitud     FLOAT NOT NULL,
    fecha_inicio DATE NOT NULL,
    anio         INTEGER NOT NULL
);

CREATE TABLE demografia (
    id_cvegeo VARCHAR NOT NULL,
    anio      INTEGER NOT NULL,
    sexo      VARCHAR NOT NULL,
    pob_total INTEGER NOT NULL,
    PRIMARY KEY (id_cvegeo, anio, sexo)
);

CREATE TABLE danos (
    id_clave_inc    VARCHAR PRIMARY KEY,
    hojarasca       FLOAT,
    arbustivo       FLOAT,
    herbaceo        FLOAT,
    arbolado_adulto FLOAT,
    renuevo         FLOAT,
    tamanio         VARCHAR NOT NULL,
    FOREIGN KEY (id_clave_inc) REFERENCES incendios(id_clave_inc)
);

CREATE TABLE climatologia (
    id_registro          BIGINT PRIMARY KEY DEFAULT nextval('seq_registro'),
    id_variable          VARCHAR NOT NULL,
    id_clave_inc         VARCHAR NOT NULL,
    fecha_de_observacion DATE NOT NULL,
    resultado_numerico   FLOAT,
    FOREIGN KEY (id_variable)  REFERENCES diccionario(id_variable),
    FOREIGN KEY (id_clave_inc) REFERENCES incendios(id_clave_inc)
);

CREATE TABLE imagenes (
    id_clave_inc VARCHAR PRIMARY KEY,
    ruta_archivo VARCHAR,
    fecha_escena DATE,
    pct_nubes    FLOAT,
    valida       BOOLEAN,
    FOREIGN KEY (id_clave_inc) REFERENCES incendios(id_clave_inc)
);