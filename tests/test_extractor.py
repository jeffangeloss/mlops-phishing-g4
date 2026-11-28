"""Pruebas del extractor compartido de características.

Los valores esperados salen de filas reales del CSV de PhiUSIIL (por ejemplo, la URL
https://www.dkom.hr tiene DomainLength 11, NoOfSubDomain 1 y CharContinuationRate 1.0),
así que fijan las definiciones que docs/concordancia_extractor.md mide en todo el conjunto.
"""
import pandas as pd
import pytest

from comun import caracteristicas
from extractor import CARACTERISTICAS, ExtractorURL, caracteristicas_de_url, partes_url

TABLA_TLD = {"hr": 0.000573, "com": 0.522907, "br": 0.009442}


def extraer(url, prob_caracter=None):
    return caracteristicas_de_url(url, TABLA_TLD, prob_caracter or {})


def test_orden_igual_al_contrato():
    assert CARACTERISTICAS == caracteristicas()


def test_partes_de_una_url():
    p = partes_url("HTTPS://www.Cavernas.org.br/ruta?a=1")
    assert p["host"] == "www.cavernas.org.br"
    assert p["tld"] == "br"
    assert p["nucleo"] == "cavernas.org"
    assert p["cuerpo"] == "cavernas.org.br/ruta?a=1"


def test_dominio_subdominios_y_tld_como_en_phiusiil():
    c = extraer("https://www.dkom.hr")
    assert c["DomainLength"] == 11
    assert c["NoOfSubDomain"] == 1
    assert c["TLDLength"] == 2
    assert c["TLDLegitimateProb"] == pytest.approx(0.000573)
    assert c["CharContinuationRate"] == pytest.approx(1.0)


@pytest.mark.parametrize("url, tasa", [
    ("http://ethereum-uma.com", 0.75),
    ("https://www.cavernas.org.br", 0.75),
    ("https://www.rewview.co.kr", 0.8),
])
def test_tasa_de_continuidad_como_en_phiusiil(url, tasa):
    assert extraer(url)["CharContinuationRate"] == pytest.approx(tasa)


def test_dominio_con_ip():
    c = extraer("http://43.130.2.171/v3/signin")
    assert c["IsDomainIP"] == 1
    assert c["TLDLegitimateProb"] == 0.0     # un TLD que no está en la tabla


def test_ofuscacion_cuenta_secuencias_hexadecimales():
    c = extraer("https://s3.amazonaws.com/index%20%284%29.html")
    assert c["HasObfuscation"] == 1
    assert c["NoOfObfuscatedChar"] == 9
    assert c["ObfuscationRatio"] == pytest.approx(9 / c["URLLength"])


def test_conteos_de_caracteres():
    c = extraer("https://login.banco-x.com/a?u=1&p=2")
    assert c["NoOfEqualsInURL"] == 2
    assert c["NoOfQMarkInURL"] == 1
    assert c["NoOfAmpersandInURL"] == 1
    assert c["NoOfDegitsInURL"] == 2
    assert c["URLLength"] == len("https://login.banco-x.com/a?u=1&p=2")


def test_mayusculas_y_espacios_no_cambian_el_resultado():
    assert extraer("  HTTPS://WWW.DKOM.HR ") == extraer("https://www.dkom.hr")


def test_url_sin_esquema_ni_punto_no_falla():
    c = extraer("localhost")
    assert c["TLDLength"] == 0
    assert c["DomainLength"] == 9


def test_fit_aprende_tablas_solo_de_los_datos_recibidos():
    ent = pd.DataFrame({"URL": ["https://www.a.com", "http://b.org"], "TLD": ["com", "org"],
                        "TLDLegitimateProb": [0.5, 0.1]})
    ext = ExtractorURL().fit(ent)
    assert ext.prob_tld_ == {"com": 0.5, "org": 0.1}
    assert sum(ext.prob_caracter_.values()) == pytest.approx(1.0)
    nuevo = ext.transform(pd.DataFrame({"URL": ["https://www.c.net"]}))
    assert nuevo.loc[0, "TLDLegitimateProb"] == 0.0   # .net no se vio en entrenamiento


def test_transform_solo_necesita_la_url_y_devuelve_las_20_columnas():
    ent = pd.DataFrame({"URL": ["https://www.a.com"], "TLD": ["com"], "TLDLegitimateProb": [0.5]})
    ext = ExtractorURL().fit(ent)
    salida = ext.transform(pd.DataFrame({"URL": ["https://www.a.com", "http://1.2.3.4/x"]}))
    assert list(salida.columns) == CARACTERISTICAS
    assert len(salida) == 2
    assert salida.dtypes.eq("float64").all()


def test_misma_url_mismo_vector_en_lote_y_sola():
    ent = pd.DataFrame({"URL": ["https://www.a.com", "http://b.org/x"], "TLD": ["com", "org"],
                        "TLDLegitimateProb": [0.5, 0.1]})
    ext = ExtractorURL().fit(ent)
    lote = ext.transform(ent[["URL"]])
    sola = ext.transform(pd.DataFrame({"URL": ["http://b.org/x"]}))
    assert lote.iloc[1].tolist() == sola.iloc[0].tolist()
