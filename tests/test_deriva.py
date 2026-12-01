"""Pruebas de las funciones puras del monitoreo de deriva (sin datos reales ni red)."""
import numpy as np
import pandas as pd

from deriva import bordes_desde_entrenamiento, proporciones, psi


def continua(media, n=20000, semilla=0):
    return pd.Series(np.random.default_rng(semilla).normal(media, 1.0, n))


def test_misma_distribucion_da_psi_cercano_a_cero():
    assert psi(continua(0, semilla=1), continua(0, semilla=2), 10) < 0.01


def test_distribucion_desplazada_supera_el_umbral_de_alerta():
    assert psi(continua(0, semilla=1), continua(2, semilla=2), 10) > 0.25


def test_pocos_enteros_tienen_bordes_a_mitad_de_camino():
    x = pd.Series([0, 1, 1, 2, 2, 2, 3, 3, 3, 3])
    assert list(bordes_desde_entrenamiento(x, 10)) == [0.5, 1.5, 2.5]


def test_caracteristica_continua_usa_deciles_sin_repetir_bordes():
    bordes = bordes_desde_entrenamiento(continua(0), 10)
    assert len(bordes) == 9
    assert (np.diff(bordes) > 0).all()


def test_un_valor_mayor_que_todo_el_entrenamiento_cae_en_el_ultimo_intervalo():
    bordes = bordes_desde_entrenamiento(pd.Series([0, 1, 2, 3] * 5), 10)
    p = proporciones(pd.Series([1000.0]), bordes)
    assert len(p) == len(bordes) + 1
    assert p[-1] == 1.0 and p[:-1].sum() == 0.0
    x = continua(0)
    assert proporciones(pd.Series([x.max() + 1]), bordes_desde_entrenamiento(x, 10))[-1] == 1.0


def test_las_proporciones_suman_uno():
    x = continua(0)
    bordes = bordes_desde_entrenamiento(x, 10)
    assert np.isclose(proporciones(x, bordes).sum(), 1.0)
    assert np.isclose(proporciones(pd.Series([-50.0, 0.0, 50.0]), bordes).sum(), 1.0)
