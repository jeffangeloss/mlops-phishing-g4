CREATE TABLE IF NOT EXISTS deriva_conteos (
    entorno TEXT NOT NULL,
    version_modelo TEXT NOT NULL,
    referencia TEXT NOT NULL,
    hora_utc TIMESTAMPTZ NOT NULL,
    caracteristica TEXT NOT NULL,
    intervalo SMALLINT NOT NULL CHECK (intervalo >= 0),
    cantidad BIGINT NOT NULL CHECK (cantidad > 0),
    PRIMARY KEY (entorno, version_modelo, referencia, hora_utc, caracteristica, intervalo)
);
