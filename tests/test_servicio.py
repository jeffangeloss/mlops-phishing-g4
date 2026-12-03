"""Pruebas del servicio: arranque, salud, validación de la entrada, límite de tasa, errores de
inferencia y monitoreo operativo.

El modelo de estas pruebas es un Pipeline pequeño con el extractor real y un clasificador
trivial. Con el modelo registrado, el servicio se prueba dentro de la imagen en el
workflow docker.yml.
"""
import json
import logging
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest
from fastapi.testclient import TestClient
from psycopg import OperationalError
from sklearn.dummy import DummyClassifier
from sklearn.pipeline import Pipeline

from extractor import ExtractorURL
from modelo import ModeloConUmbral
from servicio import AVISO, ERROR_INFERENCIA, LARGO_MAXIMO_URL, LimiteTasa, formato_url_valido, limite_por_minuto

CSV_PHIUSIIL = Path(__file__).resolve().parents[1] / "data" / "raw" / "PhiUSIIL_Phishing_URL_Dataset.csv"
CSV_LEGITIMAS = Path(__file__).resolve().parents[1] / "data" / "raw" / "legitimas_con_ruta.csv"


def cliente_sin_modelo(monkeypatch, tmp_path, **opciones):
    monkeypatch.setenv("MODELO_LOCAL", str(tmp_path))   # carpeta vacía: no hay modelo exportado
    monkeypatch.delenv("LIMITE_SOLICITUDES_POR_MINUTO", raising=False)
    monkeypatch.delenv("DERIVA_DATABASE_URL", raising=False)
    import servicio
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


def test_las_solicitudes_de_la_sonda_no_entran_a_la_deriva(monkeypatch, tmp_path):
    import servicio
    observaciones = []
    with cliente_sin_modelo(monkeypatch, tmp_path) as c:
        servicio.app.state.deriva = SimpleNamespace(registrar=lambda *args: observaciones.append(args))
        modelo = modelo_pequeno()
        modelo.referencia_deriva = {"referencia": "prueba"}
        con_modelo(modelo)
        assert c.post("/predecir", json={"url": "https://www.a.com"}, headers={"X-Sonda": "monitoreo"}).status_code == 200
        assert c.post("/predecir", json={"url": "https://www.b.org"}).status_code == 200
    assert len(observaciones) == 1
    assert observaciones[0][0:2] == ("prueba", modelo.referencia_deriva)
    assert "URL" not in observaciones[0][2]


def test_deriva_informa_si_el_modelo_anterior_no_tiene_referencia(monkeypatch, tmp_path):
    import servicio
    with cliente_sin_modelo(monkeypatch, tmp_path) as c:
        servicio.app.state.deriva = SimpleNamespace()
        con_modelo(modelo_pequeno())
        assert c.get("/deriva").json()["estado"] == "sin_referencia"


@pytest.mark.parametrize(
    "entorno, campo_distinto",
    [("staging", None), ("staging", "version"), ("staging", "commit"),
     ("staging", "huella_datos_sha256"), ("staging", "run_id"), ("produccion", None)],
)
def test_la_imagen_solo_usa_la_referencia_historica_del_modelo_v4_en_staging(
    monkeypatch, tmp_path, entorno, campo_distinto
):
    import servicio

    ruta = Path(servicio.__file__).parent / "referencias_deriva" / "v4.json"
    historico = json.loads(ruta.read_text(encoding="utf-8"))
    meta = {"version": "4", "commit": historico["commit_entrenamiento"],
            "huella_datos_sha256": historico["huella_datos_sha256"], "run_id": historico["run_id"]}
    if campo_distinto:
        meta[campo_distinto] = "otra"
    (tmp_path / "MLmodel").touch()
    (tmp_path / "version.json").write_text(json.dumps(meta), encoding="utf-8")
    modelo = modelo_pequeno()
    monkeypatch.setenv("DERIVA_ENTORNO", entorno)
    monkeypatch.setattr(servicio.mlflow.sklearn, "load_model", lambda _: modelo)
    with cliente_sin_modelo(monkeypatch, tmp_path) as c:
        observaciones = []
        servicio.app.state.deriva = SimpleNamespace(
            registrar=lambda version, referencia, valores: observaciones.append(referencia),
            informe=lambda version, referencia: {"estado": "muestra_insuficiente", "muestras": len(observaciones)},
        )
        assert c.post("/predecir", json={"url": "https://ejemplo.example/"}).status_code == 200
        informe = c.get("/deriva").json()
    if entorno == "staging" and not campo_distinto:
        assert observaciones == [historico["referencia_deriva"]]
        assert informe == {"estado": "muestra_insuficiente", "muestras": 1}
    else:
        assert observaciones == []
        assert informe["estado"] == "sin_referencia"


def test_la_caida_de_postgres_no_rompe_la_inferencia(monkeypatch, tmp_path, caplog):
    import servicio

    def falla(*_):
        raise OperationalError("detalle privado")

    with cliente_sin_modelo(monkeypatch, tmp_path) as c:
        servicio.app.state.deriva = SimpleNamespace(registrar=falla, informe=falla)
        modelo = modelo_pequeno()
        modelo.referencia_deriva = {"referencia": "prueba"}
        con_modelo(modelo)
        assert c.post("/predecir", json={"url": "https://www.a.com"}).status_code == 200
        assert c.get("/deriva").json()["estado"] == "indisponible"
    assert "detalle privado" not in caplog.text


# --- Formato de la URL (informe 4.4: el endpoint valida el formato) ---

VALIDAS = ["https://www.google.com", "http://a.com", "HTTPS://A.COM/Ruta", "http://192.168.10.5/wp-admin",
           "https://a.com:8080/x?y=1#z", "https://usuario@a.com/x", "http://a.com/ruta con espacio?q=a b",
           "http://sub_dominio.a-b.com", "http://a.com/\x91t"]
INVALIDAS = ["hola mundo", "www.google.com", "ftp://a.com", "javascript:alert(1)", "http://", "https://localhost",
             "http:///ruta", "http://999.1.1.1", "http://1.2.3", "http://a.com:abc", "http://a.com:99999",
             "http://a b.com", "http://us er@a.com", "http://a.com/x\ny", "http://a.com/\x00", "http://a..com",
             "http://a.com\t/x", "http://[::1]/", "http://a.com/x\x7f", "", " "]


@pytest.mark.parametrize("url", VALIDAS)
def test_formato_url_valido_acepta(url):
    assert formato_url_valido(url)


@pytest.mark.parametrize("url", INVALIDAS)
def test_formato_url_valido_rechaza(url):
    assert not formato_url_valido(url)


def test_las_entradas_con_formato_invalido_responden_422(monkeypatch, tmp_path):
    with cliente_sin_modelo(monkeypatch, tmp_path) as c:
        con_modelo(modelo_pequeno())
        for url in ("hola mundo", "www.google.com", "ftp://a.com", "javascript:alert(1)", "http://",
                    "https://localhost", "   hola mundo   "):
            assert c.post("/predecir", json={"url": url}).status_code == 422, url


def test_la_validacion_aplica_antes_que_el_503(monkeypatch, tmp_path):
    with cliente_sin_modelo(monkeypatch, tmp_path) as c:    # sin modelo
        assert c.post("/predecir", json={"url": "hola mundo"}).status_code == 422


def test_url_con_espacios_en_la_ruta_y_con_ipv4_se_acepta_y_urllength_es_su_largo(monkeypatch, tmp_path):
    with cliente_sin_modelo(monkeypatch, tmp_path) as c:
        con_modelo(modelo_pequeno())
        for url in ("https://www.a.com/ruta con espacio?q=a b", "http://192.168.10.5/wp-admin/index.html"):
            r = c.post("/predecir", json={"url": f"  {url}  "})   # espacios alrededor: la ruta los quita
            assert r.status_code == 200, r.text
            assert r.json()["caracteristicas"]["URLLength"] == len(url)


def test_la_respuesta_lleva_el_aviso_de_evaluacion_automatizada(monkeypatch, tmp_path):
    with cliente_sin_modelo(monkeypatch, tmp_path) as c:
        con_modelo(modelo_pequeno())
        r = c.post("/predecir", json={"url": "https://www.a.com"})
        descripcion = c.get("/openapi.json").json()["info"]["description"]
    assert r.json()["aviso"] == AVISO
    assert "evaluación automatizada" in AVISO and "evaluación automatizada" in descripcion


@pytest.mark.skipif(not (CSV_PHIUSIIL.exists() and CSV_LEGITIMAS.exists()), reason="los CSV de datos no están en el CI")
def test_ninguna_url_de_los_csv_reales_se_rechaza_por_formato():
    for ruta in (CSV_PHIUSIIL, CSV_LEGITIMAS):
        urls = pd.read_csv(ruta, usecols=["URL"], dtype=str, keep_default_na=False)["URL"]
        rechazadas = [u[:80] for u in urls if len(u) <= LARGO_MAXIMO_URL and not formato_url_valido(u.strip())]
        assert rechazadas == [], f"{ruta.name}: {len(rechazadas)} rechazadas, por ejemplo {rechazadas[:3]}"


# --- Errores durante la inferencia (informe, tabla 4.1) ---

class ModeloQueFallaConLaURL(ModeloQueFalla):
    def predict_proba(self, X):
        raise ValueError(f"no pude con {X.iloc[0, 0]}")


def test_un_fallo_de_inferencia_responde_500_json_y_no_registra_la_url_ni_el_mensaje(monkeypatch, tmp_path, caplog):
    caplog.set_level(logging.INFO)
    with cliente_sin_modelo(monkeypatch, tmp_path) as c:
        con_modelo(ModeloQueFallaConLaURL())
        r = c.post("/predecir", json={"url": "https://banco.example/login?token=secreto123"})
        m = c.get("/metricas").json()
    assert r.status_code == 500
    assert r.json() == {"detail": ERROR_INFERENCIA}
    assert "ValueError" in caplog.text and "/predecir" in caplog.text
    assert "secreto123" not in caplog.text and "banco.example" not in caplog.text and "no pude con" not in caplog.text
    assert m["rutas"]["/predecir"]["errores_servidor"] == 1      # el middleware lo cuenta como 5xx


# --- Límite de tasa ---

class RelojFalso:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def con_limite(maximo, **opciones):
    import servicio
    reloj = RelojFalso()
    servicio.app.state.limite = LimiteTasa(maximo, reloj=reloj, **opciones)   # después del arranque, que crea el suyo
    return reloj


def pedir(c, **cabeceras):
    return c.post("/predecir", json={"url": "https://www.a.com"}, headers=cabeceras)


def test_al_pasar_el_limite_responde_429_con_retry_after_y_vuelve_al_pasar_la_ventana(monkeypatch, tmp_path):
    with cliente_sin_modelo(monkeypatch, tmp_path) as c:
        con_modelo(modelo_pequeno())
        reloj = con_limite(2)
        assert pedir(c).status_code == 200
        reloj.t += 10
        assert pedir(c).status_code == 200
        r = pedir(c)
        assert r.status_code == 429 and r.headers["Retry-After"] == "50"   # la primera marca vence en 50 s
        assert r.json()["detail"]
        reloj.t += 49
        assert pedir(c).status_code == 429
        reloj.t += 1
        assert pedir(c).status_code == 200
        m = c.get("/metricas").json()["rutas"]["/predecir"]
    assert (m["errores_cliente"], m["errores_servidor"]) == (2, 0)      # el 429 no es falla del servidor


def test_dos_clientes_distintos_no_comparten_cubeta(monkeypatch, tmp_path):
    with cliente_sin_modelo(monkeypatch, tmp_path) as c:
        con_modelo(modelo_pequeno())
        con_limite(1)
        assert pedir(c, **{"CF-Connecting-IP": "1.1.1.1"}).status_code == 200
        assert pedir(c, **{"CF-Connecting-IP": "1.1.1.1"}).status_code == 429
        assert pedir(c, **{"CF-Connecting-IP": "2.2.2.2"}).status_code == 200
        assert pedir(c).status_code == 200                    # sin cabecera: la dirección de la conexión
        assert pedir(c).status_code == 429


def test_la_cabecera_x_sonda_no_exime_del_limite(monkeypatch, tmp_path):
    with cliente_sin_modelo(monkeypatch, tmp_path) as c:
        con_modelo(modelo_pequeno())
        con_limite(1)
        assert pedir(c, **{"X-Sonda": "monitoreo"}).status_code == 200
        assert pedir(c, **{"X-Sonda": "monitoreo"}).status_code == 429


def test_el_limite_solo_aplica_a_predecir(monkeypatch, tmp_path):
    with cliente_sin_modelo(monkeypatch, tmp_path) as c:
        con_limite(1)
        assert [c.get("/salud").status_code for _ in range(3)] == [200] * 3
        assert [c.get("/metricas").status_code for _ in range(3)] == [200] * 3


def test_las_entradas_invalidas_tambien_gastan_del_limite(monkeypatch, tmp_path):
    with cliente_sin_modelo(monkeypatch, tmp_path) as c:
        con_limite(1)
        assert c.post("/predecir", json={"url": "hola mundo"}).status_code == 422
        assert c.post("/predecir", json={"url": "hola mundo"}).status_code == 429


def test_el_limite_por_minuto_sale_de_la_variable_de_entorno(monkeypatch):
    monkeypatch.delenv("LIMITE_SOLICITUDES_POR_MINUTO", raising=False)
    assert limite_por_minuto() == 120
    for valor, esperado in (("5", 5), ("0", 120), ("-3", 120), ("abc", 120), ("", 120)):
        monkeypatch.setenv("LIMITE_SOLICITUDES_POR_MINUTO", valor)
        assert limite_por_minuto() == esperado, valor


def test_el_limitador_poda_las_claves_vacias_y_no_crece_sin_tope():
    reloj = RelojFalso()
    limite = LimiteTasa(1, max_claves=2, reloj=reloj)
    assert limite.permitir("a")[0] and limite.permitir("b")[0]
    assert limite.permitir("c") == (True, 0) and len(limite._marcas) == 2     # llena de claves activas: no registra la nueva
    assert limite.permitir("a")[0] is False
    reloj.t += 61
    assert limite.permitir("c")[0] and len(limite._marcas) <= 2               # poda a y b, ya vencidas
    assert limite.permitir("c")[0] is False
