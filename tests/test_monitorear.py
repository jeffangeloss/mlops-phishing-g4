"""Pruebas de la evaluación de umbrales y de la sonda del monitoreo operativo (sin red)."""
import pytest

import monitorear
from monitorear import espera_429, evaluar, resumen_md, sondear, url_base

UMBRALES = {"latencia_p95_max_ms": 500, "tasa_errores_servidor_max": 0.01, "arranque_max_s": 180}


def resumen(p95=120.0, solicitudes=100, errores=0, muestras=100):
    return {"rutas": {"/predecir": {"solicitudes": solicitudes, "errores_servidor": errores,
                                    "tasa_errores_servidor": errores / solicitudes if solicitudes else None,
                                    "latencia_ms": {"muestras": muestras, "p95": p95}}}}


def sonda(enviadas=30, fallidas=0):
    return {"enviadas": enviadas, "fallidas": fallidas}


def indicadores(problemas):
    return {p["indicador"] for p in problemas}


def test_dentro_de_los_umbrales_no_hay_problemas():
    assert evaluar(resumen(), sonda(), 40.0, UMBRALES) == []


def test_el_monitoreo_alerta_por_deriva_concluyente_y_reporta_muestra_pequena():
    alerta = {"estado": "alerta", "muestras": 100, "umbrales": {"alerta": 0.25},
              "resultados": [{"caracteristica": "URLLength", "psi": 0.32}]}
    insuficiente = {"estado": "muestra_insuficiente", "muestras": 2, "resultados": []}
    assert indicadores(evaluar(resumen(), sonda(), 40.0, UMBRALES, deriva=alerta)) == {"deriva_entradas"}
    assert evaluar(resumen(), sonda(), 40.0, UMBRALES, deriva=insuficiente) == []


def test_consultar_deriva_admite_imagenes_anteriores(monkeypatch):
    monkeypatch.setattr(monitorear, "pedir_json", lambda url: (404, {}))
    assert monitorear.consultar_deriva("http://localhost") == {"estado": "sin_endpoint"}


def test_los_limites_exactos_todavia_cumplen():
    assert evaluar(resumen(p95=500.0, errores=1), sonda(), 180.0, UMBRALES) == []


def test_latencia_alta():
    assert indicadores(evaluar(resumen(p95=501.0), sonda(), 40.0, UMBRALES)) == {"latencia_p95_ms"}


def test_tasa_de_errores_del_servidor_alta():
    assert indicadores(evaluar(resumen(errores=2), sonda(), 40.0, UMBRALES)) == {"tasa_errores_servidor"}


def test_sin_respuestas_exitosas_no_hay_latencia_que_evaluar():
    problemas = evaluar(resumen(p95=None, errores=100, muestras=0), sonda(), 40.0, UMBRALES)
    assert indicadores(problemas) == {"latencia_p95_ms", "tasa_errores_servidor"}


def test_sin_solicitudes_a_predecir():
    assert indicadores(evaluar({"rutas": {}}, sonda(), 40.0, UMBRALES)) == {"solicitudes_predecir"}


def test_fallas_que_el_servicio_no_ve_se_cuentan_en_la_sonda():
    # Un 502 del proxy de Render o un corte de red no llegan a las métricas del servicio.
    assert indicadores(evaluar(resumen(), sonda(fallidas=1), 40.0, UMBRALES)) == {"tasa_errores_sonda"}


def test_servicio_que_no_despierta_a_tiempo():
    assert indicadores(evaluar(resumen(), sonda(), None, UMBRALES)) == {"disponibilidad"}
    assert indicadores(evaluar(resumen(), sonda(), 181.0, UMBRALES)) == {"disponibilidad"}


def test_url_base_acepta_https_y_local_y_rechaza_el_resto():
    assert url_base("https://x.onrender.com") == "https://x.onrender.com"
    assert url_base("https://x.onrender.com/") == "https://x.onrender.com"
    assert url_base("http://127.0.0.1:7860") == "http://127.0.0.1:7860"
    for mala in ("http://example.com", "ftp://x", "https://x.com/ruta", "https://x.com/?a=1",
                 "https://user:pw@x.com", "https://@x.com", "https://x.com:abc", ""):
        with pytest.raises(SystemExit):
            url_base(mala)


# --- La sonda ante el límite de tasa (429) ---

def sonda_con_respuestas(monkeypatch, n, respuestas):
    """Corre sondear con n solicitudes y las respuestas dadas, en orden: (resultado, esperas, sin usar)."""
    pendientes = list(respuestas)
    esperas = []
    monkeypatch.setattr(monitorear, "pedir_json", lambda url, cuerpo=None, timeout=30: pendientes.pop(0))
    return sondear("http://x", n, dormir=esperas.append), esperas, pendientes


def test_un_429_se_reintenta_una_vez_tras_esperar_retry_after(monkeypatch):
    r, esperas, pendientes = sonda_con_respuestas(monkeypatch, 1, [(429, {"retry_after": "7"}), (200, {})])
    assert esperas == [7.0]
    assert (r["enviadas"], r["fallidas"], r["limitadas"]) == (1, 0, 0)
    assert r["latencia_cliente_ms"]["p50"] is not None      # la respuesta del reintento cuenta como exitosa
    assert pendientes == []


def test_el_429_que_se_repite_se_cuenta_aparte_y_no_como_falla(monkeypatch):
    monkeypatch.setattr(monitorear, "pedir_json", lambda url, cuerpo=None, timeout=30: (429, {"retry_after": "1"}))
    esperas = []
    r = sondear("http://x", 3, dormir=esperas.append)
    assert (r["enviadas"], r["fallidas"], r["limitadas"]) == (3, 0, 3)
    assert esperas == [1.0, 1.0, 1.0]            # una sola espera por solicitud: no reintenta más de una vez
    assert r["latencia_cliente_ms"]["p50"] is None


def test_la_espera_del_429_tiene_tope_de_60_s_y_un_valor_por_defecto():
    assert espera_429("7") == 7.0
    assert espera_429("3600") == 60.0
    assert espera_429("-5") == 0.0
    assert espera_429(None) == 5.0 and espera_429("Wed, 21 Oct 2026 07:28:00 GMT") == 5.0
    assert espera_429("nan") == 5.0 and espera_429("inf") == 60.0


def test_otras_fallas_siguen_contando_como_fallidas(monkeypatch):
    r, _, _ = sonda_con_respuestas(monkeypatch, 2, [(502, {}), (200, {})])
    assert (r["fallidas"], r["limitadas"]) == (1, 0)


def test_los_429_no_rompen_el_criterio_de_fallas_pero_se_reportan_como_configuracion():
    problemas = evaluar(resumen(), {"enviadas": 30, "fallidas": 0, "limitadas": 5}, 40.0, UMBRALES)
    assert indicadores(problemas) == {"sonda_limitada_429"}
    assert "LIMITE_SOLICITUDES_POR_MINUTO" in problemas[0]["mensaje"]
    # Los 429 no se suman a las fallas: solo 429 no activa la tasa de errores de la sonda...
    problemas = evaluar(resumen(), {"enviadas": 30, "fallidas": 0, "limitadas": 30}, 40.0, UMBRALES)
    assert "tasa_errores_sonda" not in indicadores(problemas)
    # ... y con una falla real se reportan los dos problemas por separado.
    assert indicadores(evaluar(resumen(), {"enviadas": 30, "fallidas": 1, "limitadas": 5}, 40.0, UMBRALES)) \
        == {"tasa_errores_sonda", "sonda_limitada_429"}


def test_el_resumen_muestra_las_limitadas_y_el_mensaje_del_problema():
    s = {"enviadas": 30, "fallidas": 0, "limitadas": 4, "latencia_cliente_ms": {"p50": 90.0, "max": 120.0}}
    problemas = evaluar(resumen(), s, 40.0, UMBRALES)
    texto = resumen_md("staging", "http://x", 40.0, {}, s, {"rutas": {}}, UMBRALES, problemas)
    assert "4 limitadas (429)" in texto and "sonda_limitada_429: 4" in texto and "LIMITE_SOLICITUDES_POR_MINUTO" in texto


@pytest.mark.parametrize("estado", ["sin_referencia", "desactivada", "sin_endpoint"])
def test_produccion_no_acepta_que_la_deriva_no_se_mida(estado):
    problemas = evaluar(resumen(), sonda(), 40.0, UMBRALES, deriva={"estado": estado}, entorno="produccion")
    assert indicadores(problemas) == {"deriva_no_medida"}
    assert problemas[0]["valor"] == estado and estado in problemas[0]["mensaje"]
    texto = resumen_md("produccion", "http://x", 40.0, {}, {**sonda(), "latencia_cliente_ms": {"p50": 1, "max": 2}},
                       {"rutas": {}}, UMBRALES, problemas, {"estado": estado})
    assert f"Producción no mide la deriva de las entradas (estado {estado})" in texto


@pytest.mark.parametrize("estado", ["sin_referencia", "desactivada", "sin_endpoint"])
@pytest.mark.parametrize("entorno", ["staging", None])
def test_staging_y_sin_entorno_aceptan_la_deriva_no_medida(estado, entorno):
    assert evaluar(resumen(), sonda(), 40.0, UMBRALES, deriva={"estado": estado}, entorno=entorno) == []


def test_alerta_e_indisponible_siguen_igual_en_produccion_y_en_staging():
    alerta = {"estado": "alerta", "muestras": 100, "umbrales": {"alerta": 0.25},
              "resultados": [{"caracteristica": "URLLength", "psi": 0.32}]}
    for entorno in ("produccion", "staging", None):
        assert indicadores(evaluar(resumen(), sonda(), 40.0, UMBRALES, deriva=alerta, entorno=entorno)) \
            == {"deriva_entradas"}
        assert indicadores(evaluar(resumen(), sonda(), 40.0, UMBRALES, deriva={"estado": "indisponible"},
                                   entorno=entorno)) == {"monitoreo_deriva"}
