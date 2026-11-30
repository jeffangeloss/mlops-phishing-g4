"""Pruebas de las reglas de G1 para la versión 2 del dataset (URL legítimas con ruta).

Estas reglas evitan la fuga de datos: el archivo nuevo no puede traer URL de PhiUSIIL, ni
dominios de la partición de prueba, ni dominios de los sitios con que G4 evalúa.
"""
import pandas as pd

from comun import cargar_contrato
from construir_legitimas import dominios_candidatos, pertenece
from datos import verificar_legitimas

CONTRATO = cargar_contrato()


def archivo(urls, labels=None):
    return pd.DataFrame({"URL": urls, "TLD": ["com"] * len(urls), "label": labels or [1] * len(urls)})


def aprobado(extra, urls_principal=frozenset(), hosts_prueba=frozenset(), dominios_ood=frozenset()):
    return all(v["ok"] for v in verificar_legitimas(extra, set(urls_principal), set(hosts_prueba),
                                                     set(dominios_ood), CONTRATO))


def test_archivo_valido_pasa_g1():
    assert aprobado(archivo(["https://www.a.com/x", "https://b.org/y/z"]))


def test_url_de_phishing_en_el_archivo_rechaza_g1():
    assert not aprobado(archivo(["https://www.a.com/x", "https://b.org/y"], labels=[1, 0]))


def test_url_repetida_rechaza_g1():
    assert not aprobado(archivo(["https://www.a.com/x", "HTTPS://www.a.com/x"]))


def test_url_que_ya_esta_en_phiusiil_rechaza_g1():
    assert not aprobado(archivo(["https://www.a.com/x"]), urls_principal={"https://www.a.com/x"})


def test_dominio_de_la_particion_de_prueba_rechaza_g1():
    # Sin www, para que www.a.com y a.com cuenten como el mismo sitio.
    assert not aprobado(archivo(["https://www.a.com/x"]), hosts_prueba={"a.com"})


def test_dominio_de_los_sitios_de_g4_rechaza_g1():
    assert not aprobado(archivo(["https://news.mit.edu/2026/nota"]), dominios_ood={"mit.edu"})


def test_pertenece_reconoce_subdominios_sin_sufijos_enganosos():
    assert pertenece("news.mit.edu", {"mit.edu"})
    assert pertenece("mit.edu", {"mit.edu"})
    assert not pertenece("falsomit.edu", {"mit.edu"})


def test_candidatos_solo_de_entrenamiento_legitimo_y_fuera_de_g4():
    X_ent = pd.DataFrame({"URL": ["https://www.a.com", "https://www.b.com", "http://malo.com/x",
                                  "https://www.ulima.edu.pe"]})
    y_ent = pd.Series([1, 1, 0, 1])
    X_prueba = pd.DataFrame({"URL": ["https://b.com"]})
    candidatos = dominios_candidatos(X_ent, y_ent, X_prueba, {"ulima.edu.pe"}, n=10, semilla=1)
    assert candidatos == ["www.a.com"]   # b.com está en prueba, malo.com es phishing, ulima es de G4
