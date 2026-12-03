"""Conteos horarios del servicio en PostgreSQL, separados por ambiente y modelo."""
import hashlib
import json
from bisect import bisect_right
from datetime import datetime, timedelta, timezone

from psycopg_pool import ConnectionPool

from deriva import resumir_conteos

INCREMENTAR = """
INSERT INTO deriva_conteos (entorno, version_modelo, referencia, hora_utc, caracteristica, intervalo, cantidad)
VALUES (%s, %s, %s, %s, %s, %s, 1)
ON CONFLICT (entorno, version_modelo, referencia, hora_utc, caracteristica, intervalo)
DO UPDATE SET cantidad = deriva_conteos.cantidad + 1
"""

CONSULTAR = """
SELECT caracteristica, intervalo, SUM(cantidad)
FROM deriva_conteos
WHERE entorno = %s AND version_modelo = %s AND referencia = %s AND hora_utc >= %s AND hora_utc < %s
GROUP BY caracteristica, intervalo
"""


def huella_referencia(referencia: dict) -> str:
    return hashlib.sha256(json.dumps(referencia, sort_keys=True).encode()).hexdigest()


def inicio_hora(ahora: datetime | None) -> datetime:
    return (ahora or datetime.now(timezone.utc)).astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0)


class AlmacenDeriva:
    """Conserva solo conteos por intervalo, con una transacción por observación."""

    def __init__(self, dsn: str, entorno: str):
        if entorno not in {"local", "staging", "produccion"}:
            raise ValueError("DERIVA_ENTORNO debe ser local, staging o produccion.")
        self.entorno = entorno
        self.pool = ConnectionPool(dsn, min_size=0, max_size=4, timeout=1, open=False,
                                   kwargs={"connect_timeout": 2, "options": "-c statement_timeout=1500"})

    def __enter__(self):
        self.pool.open()
        return self

    def __exit__(self, *exc):
        self.pool.close()

    def registrar(self, version: str, referencia: dict, valores: dict, ahora: datetime | None = None) -> None:
        clave = self.entorno, str(version), huella_referencia(referencia), inicio_hora(ahora)
        filas = [(*clave, nombre, bisect_right(ref["bordes"], valores[nombre]))
                 for nombre, ref in sorted(referencia["columnas"].items())]
        with self.pool.connection() as conn, conn.cursor() as cursor:
            cursor.executemany(INCREMENTAR, filas)

    def informe(self, version: str, referencia: dict, ahora: datetime | None = None) -> dict:
        hasta = inicio_hora(ahora) + timedelta(hours=1)
        desde = hasta - timedelta(hours=24)
        observados = {nombre: [0] * len(ref["conteos"]) for nombre, ref in referencia["columnas"].items()}
        with self.pool.connection() as conn:
            for nombre, intervalo, cantidad in conn.execute(
                CONSULTAR, (self.entorno, str(version), huella_referencia(referencia), desde, hasta)
            ):
                observados[nombre][intervalo] = int(cantidad)
        return {"entorno": self.entorno, "version_modelo": str(version), "desde_utc": desde.isoformat(),
                "hasta_utc": hasta.isoformat(), **resumir_conteos(referencia, observados)}
