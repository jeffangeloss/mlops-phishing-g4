"""Pruebas con observaciones sintéticas y una base PostgreSQL de prueba opcional."""
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pandas as pd
import pytest

from deriva import crear_referencia, resumir_conteos
from deriva_trafico import AlmacenDeriva


def referencia():
    datos = pd.DataFrame({"URLLength": [20, 30, 40, 50], "NoOfSubDomain": [0, 0, 1, 1]})
    cfg = {"caracteristicas": ["URLLength", "NoOfSubDomain"], "intervalos": 10,
           "psi_revision": 0.1, "psi_alerta": 0.25}
    return crear_referencia(datos, cfg)


def test_el_resumen_distingue_distribucion_estable_desplazada_e_insuficiente():
    ref = referencia()
    estable = {"URLLength": [25, 25, 25, 25], "NoOfSubDomain": [50, 50]}
    desplazada = {"URLLength": [0, 0, 0, 100], "NoOfSubDomain": [0, 100]}
    insuficiente = {"URLLength": [0, 0, 0, 2], "NoOfSubDomain": [0, 2]}
    assert resumir_conteos(ref, estable)["estado"] == "estable"
    assert resumir_conteos(ref, desplazada)["estado"] == "alerta"
    assert resumir_conteos(ref, insuficiente)["estado"] == "muestra_insuficiente"
    assert resumir_conteos(ref, {})["estado"] == "sin_muestras"


@pytest.mark.skipif(not os.getenv("DERIVA_POSTGRES_PRUEBA"), reason="requiere PostgreSQL temporal")
def test_postgres_conserva_y_separa_conteos_tras_reabrir_la_conexion():
    dsn = os.environ["DERIVA_POSTGRES_PRUEBA"]
    ref = referencia()
    ahora = datetime(2026, 12, 2, 20, 30, tzinfo=timezone.utc)
    muestra = {"URLLength": 1200, "NoOfSubDomain": 5}
    version = uuid4().hex
    otra_version = uuid4().hex
    with AlmacenDeriva(dsn, "staging") as almacen:
        with ThreadPoolExecutor(max_workers=4) as ejecutor:
            list(ejecutor.map(lambda _: almacen.registrar(version, ref, muestra, ahora), range(100)))
        almacen.registrar(otra_version, ref, muestra, ahora)
        almacen.registrar(version, ref, muestra, ahora - timedelta(days=2))

    with AlmacenDeriva(dsn, "staging") as almacen:
        informe = almacen.informe(version, ref, ahora)
        assert informe["muestras"] == 100 and informe["estado"] == "alerta"
        assert almacen.informe(otra_version, ref, ahora)["muestras"] == 1
    with AlmacenDeriva(dsn, "produccion") as almacen:
        assert almacen.informe(version, ref, ahora)["estado"] == "sin_muestras"
