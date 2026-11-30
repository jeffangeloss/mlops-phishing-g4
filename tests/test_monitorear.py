"""Pruebas de la evaluación de umbrales del monitoreo operativo (sin red)."""
import pytest

from monitorear import evaluar, url_base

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
