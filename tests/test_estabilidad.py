"""Pruebas del resumen y de la tabla del análisis de estabilidad, con datos sintéticos (sin entrenar)."""
import math

import numpy as np
import pytest

from estabilidad import (cargar_config, combinaciones, comparar_recall, huella_predicciones, informe_md,
                         motivo_g1_invalido, resumir, tabla_filas_md, tabla_resumen_md)


def fila(eje, sm, sv, recall, g4=None, umbral=0.2):
    return {"eje": eje, "semilla_modelo": sm, "semilla_validacion": sv, "umbral": umbral, "recall": recall,
            "precision": 0.99, "f1": 0.98, "fn": 10, "fp": 20, "g4": g4, "huella_predicciones": "ab" * 32}


FILAS = [fila("base", 42, 42, 0.990, 0.10), fila("A", 7, 42, 0.992, 0.12), fila("B", 42, 7, 0.988, 0.14)]


def test_resumen_media_desviacion_minimo_maximo():
    r = resumir(FILAS)["recall"]
    assert r["n"] == 3
    assert r["media"] == pytest.approx(0.990)
    assert r["desviacion"] == pytest.approx(0.002)  # ddof=1: sqrt(((0)^2 + 0.002^2 + 0.002^2) / 2)
    assert (r["minimo"], r["maximo"]) == (0.988, 0.992)


def test_la_desviacion_usa_ddof_1():
    r = resumir([fila("base", 42, 42, 1.0), fila("A", 7, 42, 0.0)])["recall"]
    assert r["desviacion"] == pytest.approx(math.sqrt(0.5))


def test_resumen_ignora_g4_no_evaluada_y_sin_valores_queda_vacio():
    assert resumir(FILAS)["g4"]["n"] == 3
    sin_g4 = [fila("base", 42, 42, 0.99), fila("A", 7, 42, 0.98)]
    assert resumir(sin_g4)["g4"] is None


def test_con_un_solo_valor_no_hay_desviacion():
    r = resumir([fila("base", 42, 42, 0.99)])["recall"]
    assert r["desviacion"] is None and r["media"] == r["minimo"] == r["maximo"] == 0.99


def test_comparacion_con_el_piso_de_g3():
    c = comparar_recall(resumir(FILAS), 0.989)
    assert c["minimo_cumple"] is False and c["media_cumple"] is True
    assert comparar_recall(resumir(FILAS), 0.98)["minimo_cumple"] is True


def test_combinaciones_entrenan_la_base_una_sola_vez():
    plan = combinaciones([42, 7, 13, 21, 99], [42, 7, 13, 21, 99], 42, 42)
    assert len(plan) == 9
    assert plan[0] == {"eje": "base", "semilla_modelo": 42, "semilla_validacion": 42}
    assert [(c["semilla_modelo"], c["semilla_validacion"]) for c in plan if c["eje"] == "A"] == \
        [(7, 42), (13, 42), (21, 42), (99, 42)]
    assert [(c["semilla_modelo"], c["semilla_validacion"]) for c in plan if c["eje"] == "B"] == \
        [(42, 7), (42, 13), (42, 21), (42, 99)]


def test_el_yaml_del_repositorio_define_nueve_entrenamientos():
    cfg = cargar_config()
    assert len(combinaciones(cfg["semillas_modelo"], cfg["semillas_validacion"], 42, 42)) == 9


def test_tabla_de_entrenamientos():
    lineas = tabla_filas_md(FILAS).splitlines()
    assert len(lineas) == 2 + len(FILAS)
    assert lineas[0].startswith("| Eje | Semilla modelo | Semilla validación | Umbral | Recall")
    assert lineas[2] == "| base | 42 | 42 | 0.20 | 0.9900 | 0.9900 | 0.9800 | 10 | 20 | 10.00% | `abababababab` |"
    assert "n/d" in tabla_filas_md([fila("base", 42, 42, 0.99)]).splitlines()[2]


def test_tabla_de_resumen():
    lineas = tabla_resumen_md(resumir(FILAS)).splitlines()
    assert len(lineas) == 2 + 7
    recall = next(x for x in lineas if x.startswith("| Recall"))
    assert recall == "| Recall | 3 | 0.9900 | 0.00200 | 0.9880 | 0.9920 |"
    assert next(x for x in lineas if x.startswith("| G4")) == "| G4 (legítimas bloqueadas) | 3 | 12.00% | 2.000% | 10.00% | 14.00% |"


def test_informe_incluye_la_comparacion_y_avisa_si_g4_no_se_evaluo():
    contexto = {"semilla_prueba": 42, "huella_datos": "f" * 64, "commit": None}
    resumen = resumir(FILAS)
    texto = informe_md(FILAS, resumen, comparar_recall(resumen, 0.98), contexto)
    assert "el mínimo 0.9880 cumple y la media 0.9900 cumple" in texto
    assert "G4 no se evaluó" not in texto
    sin_g4 = [fila("base", 42, 42, 0.99)]
    resumen = resumir(sin_g4)
    assert "G4 no se evaluó" in informe_md(sin_g4, resumen, comparar_recall(resumen, 0.98), contexto)


def test_g1_ausente_o_rechazado_no_sirve_de_aval():
    assert "src/datos.py" in motivo_g1_invalido(None)
    assert "rechazó" in motivo_g1_invalido({"estado": "rechazado"})
    assert motivo_g1_invalido({"estado": "aprobado"}) is None


def test_huella_de_predicciones_es_estable_y_redondea_a_12_decimales():
    p = np.array([0.1, 0.25, 0.9])
    assert huella_predicciones(p) == huella_predicciones(p + 1e-14)
    assert huella_predicciones(p) != huella_predicciones(p + 1e-6)
