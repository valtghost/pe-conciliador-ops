-- Esquema de pe-conciliador-ops. Los importes se guardan como TEXT (Decimal exacto);
-- las consultas de resumen los convierten con CAST(... AS REAL) solo para sumar.

CREATE TABLE IF NOT EXISTS corridas (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    inicio              TEXT NOT NULL,
    fin                 TEXT,
    archivo_movimientos TEXT NOT NULL,
    archivo_referencia  TEXT NOT NULL,
    sha256_movimientos  TEXT NOT NULL,
    sha256_referencia   TEXT NOT NULL,
    version_reglas      TEXT NOT NULL,
    parametros_json     TEXT NOT NULL,
    estado              TEXT NOT NULL CHECK (estado IN ('completada')),
    total_movimientos   INTEGER NOT NULL DEFAULT 0,
    total_hallazgos     INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_corridas_hashes
    ON corridas (sha256_movimientos, sha256_referencia, version_reglas);

CREATE TABLE IF NOT EXISTS movimientos (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    corrida_id           INTEGER NOT NULL REFERENCES corridas (id),
    linea_origen         INTEGER NOT NULL,
    id_origen            TEXT NOT NULL DEFAULT '',
    fecha_emision        TEXT,
    fecha_contable       TEXT,
    tipo_movimiento      TEXT NOT NULL DEFAULT '',
    tipo_comprobante     TEXT NOT NULL DEFAULT '00',
    serie                TEXT NOT NULL DEFAULT '',
    numero               TEXT NOT NULL DEFAULT '',
    tipo_doc_contraparte TEXT NOT NULL DEFAULT '0',
    doc_contraparte      TEXT NOT NULL DEFAULT '',
    contraparte          TEXT NOT NULL DEFAULT '',
    contraparte_norm     TEXT NOT NULL DEFAULT '',
    moneda               TEXT NOT NULL DEFAULT '',
    cantidad             TEXT,
    precio_unitario      TEXT,
    monto                TEXT,
    monto_pen            TEXT,
    descripcion          TEXT NOT NULL DEFAULT '',
    UNIQUE (corrida_id, linea_origen)
);
CREATE INDEX IF NOT EXISTS idx_mov_corrida ON movimientos (corrida_id);

CREATE TABLE IF NOT EXISTS tipo_cambio (
    corrida_id INTEGER NOT NULL REFERENCES corridas (id),
    fecha      TEXT NOT NULL,
    compra     TEXT NOT NULL,
    venta      TEXT NOT NULL,
    PRIMARY KEY (corrida_id, fecha)
);

CREATE TABLE IF NOT EXISTS hallazgos (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    corrida_id          INTEGER NOT NULL REFERENCES corridas (id),
    movimiento_id       INTEGER NOT NULL REFERENCES movimientos (id),
    regla               TEXT NOT NULL,
    severidad           TEXT NOT NULL CHECK (severidad IN ('alta', 'media', 'info')),
    clave               TEXT NOT NULL DEFAULT '',
    lineas_relacionadas TEXT NOT NULL DEFAULT '',
    detalle             TEXT NOT NULL,
    UNIQUE (corrida_id, regla, movimiento_id, clave)
);
CREATE INDEX IF NOT EXISTS idx_hall_corrida ON hallazgos (corrida_id, severidad);
