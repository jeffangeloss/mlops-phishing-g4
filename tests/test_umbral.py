"""Pruebas del umbral de decisión elegido en validación (src/modelo.py)."""
import numpy as np
import pandas as pd
import pytest

from modelo import ModeloConUmbral, curva_de_umbrales, elegir_umbral


class PipelineFalso:
    """Devuelve como probabilidad de phishing el número que trae la columna p."""
    classes_ = np.array([0, 1])
    named_steps = {"extractor": "extractor_falso"}

    def predict_proba(self, X):
        p = np.asarray(X["p"], dtype=float)
        return np.column_stack([p, 1 - p])


def test_el_umbral_decide_la_clase():
    X = pd.DataFrame({"p": [0.2, 0.4, 0.6]})
    assert ModeloConUmbral.desde_ajustado(PipelineFalso(), 0.5).predict(X).tolist() == [1, 1, 0]
    assert ModeloConUmbral.desde_ajustado(PipelineFalso(), 0.3).predict(X).tolist() == [1, 0, 0]


def test_el_modelo_expone_probabilidad_y_pasos_del_pipeline():
    m = ModeloConUmbral.desde_ajustado(PipelineFalso(), 0.3)
    assert m.prob_positiva(pd.DataFrame({"p": [0.7]}))[0] == pytest.approx(0.7)
    assert m.named_steps["extractor"] == "extractor_falso"
    assert list(m.classes_) == [0, 1]


def test_curva_mide_recall_y_bloqueo_de_legitimas_con_ruta():
    p = [0.9, 0.6, 0.4, 0.7, 0.2]           # tres phishing y dos legítimas con ruta
    phishing = [True, True, True, False, False]
    con_ruta = [False, False, False, True, True]
    curva = curva_de_umbrales(p, phishing, con_ruta, [0.5, 0.8]).set_index("umbral")
    assert curva.loc[0.5, "recall_phishing"] == pytest.approx(2 / 3)
    assert curva.loc[0.5, "legitimas_con_ruta_bloqueadas"] == pytest.approx(1 / 2)
    assert curva.loc[0.8, "legitimas_con_ruta_bloqueadas"] == 0.0


def test_elige_el_menor_bloqueo_entre_los_que_cumplen_el_piso():
    curva = pd.DataFrame({"umbral": [0.3, 0.5, 0.7],
                          "recall_phishing": [0.999, 0.995, 0.98],
                          "legitimas_con_ruta_bloqueadas": [0.40, 0.20, 0.05]})
    e = elegir_umbral(curva, piso_recall=0.99)
    assert e["umbral"] == 0.5             # 0,7 bloquea menos pero no cumple el piso
    assert "cumple" in e["criterio"]


def test_sin_umbral_que_cumpla_el_piso_toma_el_de_mayor_recall():
    curva = pd.DataFrame({"umbral": [0.3, 0.5], "recall_phishing": [0.985, 0.97],
                          "legitimas_con_ruta_bloqueadas": [0.4, 0.2]})
    e = elegir_umbral(curva, piso_recall=0.99)
    assert e["umbral"] == 0.3
    assert "ningún" in e["criterio"]


def test_perfil_equilibrado_toma_el_mayor_recall_bajo_el_tope_de_bloqueo():
    from modelo import elegir_umbral_por_bloqueo
    curva = pd.DataFrame({"umbral": [0.2, 0.35, 0.5],
                          "recall_phishing": [0.99, 0.982, 0.975],
                          "legitimas_con_ruta_bloqueadas": [0.10, 0.049, 0.024]})
    e = elegir_umbral_por_bloqueo(curva, tope_bloqueo=0.05)
    assert e["umbral"] == 0.35            # 0,2 bloquea demasiado; 0,5 cumple pero detecta menos
    assert "5%" in e["criterio"]


def test_perfil_equilibrado_sin_umbral_bajo_el_tope_toma_el_que_menos_bloquea():
    from modelo import elegir_umbral_por_bloqueo
    curva = pd.DataFrame({"umbral": [0.2, 0.5], "recall_phishing": [0.99, 0.97],
                          "legitimas_con_ruta_bloqueadas": [0.20, 0.08]})
    assert elegir_umbral_por_bloqueo(curva, 0.05)["umbral"] == 0.5


def test_el_criterio_de_params_decide_la_regla():
    from modelo import elegir_umbral_segun
    curva = pd.DataFrame({"umbral": [0.12, 0.35], "recall_phishing": [0.990, 0.982],
                          "legitimas_con_ruta_bloqueadas": [0.166, 0.049]})
    assert elegir_umbral_segun(curva, {"criterio": "tope_bloqueo_validacion", "tope_bloqueo": 0.05}, 0.99)["umbral"] == 0.35
    assert elegir_umbral_segun(curva, {"criterio": "piso_recall"}, 0.99)["umbral"] == 0.12
