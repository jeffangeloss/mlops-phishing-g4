"""Pruebas del servicio: arranque, salud, validación de la entrada y monitoreo operativo.

El modelo de estas pruebas es un Pipeline pequeño con el extractor real y un clasificador
trivial. Con el modelo registrado, el servicio se prueba dentro de la imagen en el
workflow docker.yml.
"""
import logging

import pandas as pd
from fastapi.testclient import TestClient
from sklearn.dummy import DummyClassifier
from sklearn.pipeline import Pipeline

from extractor import ExtractorURL
from modelo import ModeloConUmbral


def cliente_sin_modelo(monkeypatch, tmp_path, **opciones):
    monkeypatch.setenv("MODELO_LOCAL", str(tmp_path))   # carpeta vacía: no hay modelo exportado
    import servicio
    monkeypatch.setattr(servicio, "LOTE", tmp_path / "lote_servicio.csv")
    servicio.estado.update({"modelo": None, "version": None, "error": None, "origen": None, "linaje": {}})
    return TestClient(servicio.app, **opciones)


def modelo_pequeno():
    X = pd.DataFrame({"URL": ["https://www.a.com", "http://login-b.xyz/x.php"], "TLD": ["com", "xyz"],
                      "TLDLegitimateProb": [0.5, 0.01]})
    pipeline = Pipeline([("extractor", ExtractorURL()), ("modelo", DummyClassifier(strategy="prior"))])
    return ModeloConUmbral.desde_ajustado(pipeline.fit(X, [1, 0]), 0.5)


class ModeloQueFalla:
    """Modelo cargado que se rompe al predecir: produce una excepción no controlada."""
    classes_ = [0, 1]

    def predict_proba(self, X):
        raise RuntimeError("falla interna del modelo")


def con_modelo(modelo):
    import servicio
    servicio.estado.update({"modelo": modelo, "version": "prueba", "error": None})


def test_sin_modelo_la_salud_lo_informa(monkeypatch, tmp_path):
    with cliente_sin_modelo(monkeypatch, tmp_path) as c:
        r = c.get("/salud").json()
    assert r["estado"] == "sin_modelo"
    assert "No hay un modelo exportado" in r["detalle"]


def test_sin_modelo_predecir_responde_503(monkeypatch, tmp_path):
    with cliente_sin_modelo(monkeypatch, tmp_path) as c:
        assert c.post("/predecir", json={"url": "https://www.a.com"}).status_code == 503


def test_url_vacia_o_demasiado_larga_se_rechaza(monkeypatch, tmp_path):
    with cliente_sin_modelo(monkeypatch, tmp_path) as c:
        assert c.post("/predecir", json={"url": ""}).status_code == 422
        assert c.post("/predecir", json={"url": "https://a.com/" + "x" * 3000}).status_code == 422
        assert c.post("/predecir", json={}).status_code == 422


def test_las_metricas_cuentan_por_ruta_y_el_503_es_error_del_servidor(monkeypatch, tmp_path):
    with cliente_sin_modelo(monkeypatch, tmp_path) as c:
        c.get("/salud")
        c.post("/predecir", json={"url": "https://www.a.com"})   # 503: no hay modelo
        c.post("/predecir", json={"url": ""})                      # 422: entrada inválida
        c.get("/metricas")
        m = c.get("/metricas").json()
    p = m["rutas"]["/predecir"]
    assert (p["solicitudes"], p["errores_servidor"], p["errores_cliente"]) == (2, 1, 1)
    assert m["rutas"]["/salud"]["exitosas"] == 1
    assert "/metricas" not in m["rutas"]       # consultar las métricas no las altera
    assert m["solicitudes_total"] == 3


def test_una_ruta_desconocida_se_agrupa_sin_guardar_su_texto(monkeypatch, tmp_path):
    with cliente_sin_modelo(monkeypatch, tmp_path) as c:
        c.get("/admin/usuario-123")
        m = c.get("/metricas").json()
    assert m["rutas"]["otra"]["errores_cliente"] == 1
    assert not any("usuario-123" in ruta for ruta in m["rutas"])


def test_una_prediccion_exitosa_suma_latencia_y_el_registro_no_lleva_la_url(monkeypatch, tmp_path, caplog):
    caplog.set_level(logging.INFO)
    with cliente_sin_modelo(monkeypatch, tmp_path) as c:
        con_modelo(modelo_pequeno())
        r = c.post("/predecir", json={"url": "https://banco.example/login?token=secreto123"})
        m = c.get("/metricas").json()
    assert r.status_code == 200
    lat = m["rutas"]["/predecir"]["latencia_ms"]
    assert lat["muestras"] == 1 and lat["p95"] > 0
    assert m["version_modelo"] == "prueba"
    assert "/predecir" in caplog.text and "200" in caplog.text
    assert "secreto123" not in caplog.text and "banco.example" not in caplog.text


def test_una_excepcion_no_controlada_cuenta_como_error_500(monkeypatch, tmp_path):
    with cliente_sin_modelo(monkeypatch, tmp_path, raise_server_exceptions=False) as c:
        con_modelo(ModeloQueFalla())
        assert c.post("/predecir", json={"url": "https://www.a.com"}).status_code == 500
        m = c.get("/metricas").json()
    assert m["rutas"]["/predecir"]["errores_servidor"] == 1


def test_las_solicitudes_de_la_sonda_no_entran_al_lote_de_deriva(monkeypatch, tmp_path):
    import servicio
    with cliente_sin_modelo(monkeypatch, tmp_path) as c:
        con_modelo(modelo_pequeno())
        assert c.post("/predecir", json={"url": "https://www.a.com"}, headers={"X-Sonda": "monitoreo"}).status_code == 200
        assert c.post("/predecir", json={"url": "https://www.b.org"}).status_code == 200
    assert len(pd.read_csv(servicio.LOTE)) == 1
