"""Pruebas de la deduplicación de URL entre entrenamiento y prueba.

Las primeras usan datos sintéticos. La última necesita el CSV real de PhiUSIIL (gitignored) y se
omite si no está, como en el CI.
"""
import pandas as pd
import pytest

from comun import cargar_params, datos_entrenamiento, quitar_repetidas, ruta_csv
from datos import regla_url_repetidas


def tabla(urls, labels=None):
    return (pd.DataFrame({"URL": urls, "TLD": ["com"] * len(urls)}),
            pd.Series(labels or [0] * len(urls), name="label"))


def test_no_deja_url_de_prueba_en_entrenamiento():
    X_ent, y_ent = tabla(["http://a.com", "http://b.com", "http://c.com"])
    X_prueba, _ = tabla(["http://b.com", "http://d.com"])
    X, y, info = quitar_repetidas(X_ent, y_ent, X_prueba, "URL")
    assert list(X["URL"]) == ["http://a.com", "http://c.com"]
    assert len(y) == 2
    assert info["filas_quitadas_por_prueba"] == 1


def test_deja_una_sola_copia_de_la_url_repetida():
    X_ent, y_ent = tabla(["http://a.com", "http://a.com", "http://a.com", "http://b.com"], [0, 0, 0, 1])
    X, y, info = quitar_repetidas(X_ent, y_ent, tabla(["http://z.com"])[0], "URL")
    assert list(X["URL"]) == ["http://a.com", "http://b.com"]
    assert list(y) == [0, 1]                     # la etiqueta sigue a su fila
    assert info == {"filas_quitadas_por_prueba": 0, "filas_repetidas_en_entrenamiento": 2}


def test_normaliza_mayusculas_y_espacios():
    X_ent, y_ent = tabla(["HTTP://A.com", " http://a.com ", "http://B.com", "http://c.com"])
    X_prueba, _ = tabla(["  http://b.COM"])
    X, _, info = quitar_repetidas(X_ent, y_ent, X_prueba, "URL")
    assert list(X["URL"]) == ["HTTP://A.com", "http://c.com"]    # conserva el texto original
    assert info == {"filas_quitadas_por_prueba": 1, "filas_repetidas_en_entrenamiento": 1}


def test_no_toca_la_prueba_ni_cuenta_dos_veces():
    X_ent, y_ent = tabla(["http://a.com", "http://a.com", "http://b.com"])
    X_prueba, _ = tabla(["http://a.com", "http://a.com"])
    antes = X_prueba.copy()
    X, _, info = quitar_repetidas(X_ent, y_ent, X_prueba, "URL")
    pd.testing.assert_frame_equal(X_prueba, antes)
    assert list(X["URL"]) == ["http://b.com"]
    # Las dos copias de entrenamiento salen por estar en la prueba, no por repetidas.
    assert info == {"filas_quitadas_por_prueba": 2, "filas_repetidas_en_entrenamiento": 0}


def test_regla_g1_informativa_nunca_rechaza():
    X, _ = tabla(["http://a.com", "HTTP://a.com", "http://b.com", "http://c.com", "http://c.com"])
    regla = regla_url_repetidas(X, "URL")
    assert regla["ok"] is True
    assert "2 URL repetidas en 4 filas" in regla["detalle"]
    assert regla_url_repetidas(tabla(["http://a.com"])[0], "URL")["ok"] is True


PARAMS = cargar_params()
HAY_CSV = ruta_csv(PARAMS).exists()


@pytest.mark.skipif(not HAY_CSV, reason="falta el CSV de PhiUSIIL")
def test_datos_reales_sin_url_de_prueba_en_entrenamiento():
    X_ent, X_prueba, y_ent, _, info = datos_entrenamiento(PARAMS, con_info=True)
    norm = lambda s: s.astype(str).str.strip().str.lower()
    assert not set(norm(X_ent["URL"])) & set(norm(X_prueba["URL"]))
    assert len(X_prueba) == 47159
    assert info["filas_quitadas_por_prueba"] == 143
    assert info["filas_repetidas_en_entrenamiento"] == 266
    assert not norm(X_ent["URL"]).duplicated().any()     # tampoco quedan repetidas dentro
    assert len(X_ent) == len(y_ent)
    # La firma pública sigue devolviendo cuatro elementos.
    assert len(datos_entrenamiento(PARAMS)) == 4
