"""Pruebas de la compuerta G1 (contrato de datos).

Usan un DataFrame sintético construido desde contrato_datos.yaml, así que no
necesitan el CSV de PhiUSIIL y corren en el CI sin descargar datos.
"""
import pandas as pd

from comun import cargar_contrato, caracteristicas
from datos import verificar_contrato


def df_valido(filas: int = 4) -> pd.DataFrame:
    """Filas que cumplen cada regla del contrato, con las dos clases presentes."""
    contrato = cargar_contrato()
    datos = {}
    for col, regla in contrato["caracteristicas"].items():
        if regla["tipo"] == "binario":
            datos[col] = [i % 2 for i in range(filas)]
        elif regla["tipo"] == "entero":
            datos[col] = [regla.get("min", 0) + i for i in range(filas)]
        else:  # real entre 0 y 1
            datos[col] = [0.1 + 0.2 * i for i in range(filas)]
    datos[contrato["etiqueta"]["columna"]] = [i % 2 for i in range(filas)]
    datos[contrato["entrada"]["url"]] = [f"https://www.sitio{i}.com" for i in range(filas)]
    datos[contrato["entrada"]["tld"]] = ["com"] * filas
    return pd.DataFrame(datos)


def aprobado(df: pd.DataFrame) -> bool:
    return all(v["ok"] for v in verificar_contrato(df, cargar_contrato()))


def test_contrato_tiene_20_caracteristicas():
    assert len(caracteristicas()) == 20


def test_phishing_es_la_clase_positiva():
    etiqueta = cargar_contrato()["etiqueta"]
    assert etiqueta["clase_positiva"] == 0
    assert etiqueta["nombres"][0] == "phishing"


def test_datos_validos_pasan_g1():
    assert aprobado(df_valido())


def test_columna_faltante_rechaza_g1():
    assert not aprobado(df_valido().drop(columns=["URLLength"]))


def test_ratio_fuera_de_rango_rechaza_g1():
    df = df_valido()
    df.loc[0, "LetterRatioInURL"] = 1.5
    assert not aprobado(df)


def test_binario_con_otro_valor_rechaza_g1():
    df = df_valido()
    df.loc[0, "IsDomainIP"] = 2
    assert not aprobado(df)


def test_sin_columna_url_rechaza_g1():
    assert not aprobado(df_valido().drop(columns=["URL"]))


def test_url_vacia_rechaza_g1():
    df = df_valido()
    df.loc[0, "URL"] = "  "
    assert not aprobado(df)


def test_una_sola_clase_rechaza_g1():
    df = df_valido()
    df["label"] = 1
    assert not aprobado(df)
