"""Pruebas del resumen de cifras del escenario automatizado (sin red)."""
from collections import defaultdict

from metricas_pipeline import (analizar_despliegue, coma, disparo, documento, grupos_reproducidos, marcar_despliegues,
                               motivo_g6, resumen_minutos)

LOG_CD = """2026-11-22T17:30:22.1335695Z   ENTORNO: staging
2026-11-22T17:32:41.1073647Z [desplegar] Render aceptó el despliegue de ghcr.io/u/mlops-phishing-api:v8-7875dec (HTTP 200); esperando ...
2026-11-22T17:32:41.2917319Z   /salud: versión 8, estado ok, exportado 2026-11-21T23:38:10+00:00
2026-11-22T17:33:21.5644370Z   /salud: versión 8, estado ok, exportado 2026-11-22T17:30:55+00:00
2026-11-22T17:33:21.5656710Z [desplegar] En línea: https://x.onrender.com sirve la versión 8
"""

# CD que comprobaba solo la versión, no la exportación.
LOG_SIN_VERIFICAR = """2026-11-21T23:33:40.0000000Z   ENTORNO: staging
2026-11-21T23:35:59.1000000Z [desplegar] Render aceptó el despliegue de ghcr.io/u/mlops-phishing-api:v8-80014d4 (HTTP 200); esperando ...
2026-11-21T23:35:59.3000000Z   /salud: versión 8, estado ok
2026-11-21T23:35:59.4000000Z [desplegar] En línea: https://x.onrender.com sirve la versión 8
"""

LOG_SIN_RENDER = """2026-11-21T17:32:50.0000000Z   ENTORNO: staging
2026-11-21T17:34:40.0000000Z ##[warning]La imagen ghcr.io/u/mlops-phishing-api:v8-abc quedó publicada, pero el servicio de Render de staging no está configurado (faltan su deploy hook o su URL).
"""


def test_resumen_minutos():
    assert resumen_minutos([120, 180, 150]) == {"n": 3, "mediana_min": 2.5, "min_min": 2.0, "max_min": 3.0}
    assert resumen_minutos([60, 120])["mediana_min"] == 1.5
    assert resumen_minutos([]) == {"n": 0, "mediana_min": None, "min_min": None, "max_min": None}


def test_disparo_automatico_o_a_pedido():
    assert [disparo(e) for e in ("push", "pull_request", "schedule", "workflow_dispatch")] == [
        "automático", "automático", "automático", "a pedido"]


def test_analizar_un_despliegue_en_render():
    assert analizar_despliegue(LOG_CD) == {"entorno": "staging", "imagen": "ghcr.io/u/mlops-phishing-api:v8-7875dec",
                                           "version": 8, "segundos_render": 40.5, "verificado": True}


def test_un_despliegue_que_no_comprobo_la_exportacion_no_queda_verificado():
    d = analizar_despliegue(LOG_SIN_VERIFICAR)
    assert d["verificado"] is False and d["segundos_render"] == 0.3


def test_un_cd_sin_servicio_configurado_no_cuenta_como_despliegue():
    assert analizar_despliegue(LOG_SIN_RENDER) is None


def test_marcar_reversiones_por_entorno():
    despliegues = [
        {"inicio": "2026-11-21T23:33:36Z", "entorno": "staging", "version": 8},
        {"inicio": "2026-11-21T23:37:38Z", "entorno": "staging", "version": 8},
        {"inicio": "2026-11-22T10:00:00Z", "entorno": "produccion", "version": 3},
        {"inicio": "2026-11-22T18:17:28Z", "entorno": "staging", "version": 7},
        {"inicio": "2026-11-22T18:25:00Z", "entorno": "staging", "version": 8},
    ]
    tipos = [d["tipo"] for d in marcar_despliegues(despliegues)]
    assert tipos == ["primer despliegue", "redespliegue", "primer despliegue", "reversión", "promoción"]


def test_marcar_ordena_por_fecha_antes_de_comparar():
    despliegues = [{"inicio": "2026-11-22T12:00:00Z", "entorno": "staging", "version": 7},
                   {"inicio": "2026-11-22T11:00:00Z", "entorno": "staging", "version": 8}]
    assert [(d["version"], d["tipo"]) for d in marcar_despliegues(despliegues)] == [
        (8, "primer despliegue"), (7, "reversión")]


def test_grupos_de_versiones_con_predicciones_identicas():
    versiones = [{"version": "1", "huella_predicciones": "c"}, {"version": "2", "huella_predicciones": "a"},
                 {"version": "3", "huella_predicciones": "a"}, {"version": "4", "huella_predicciones": "b"},
                 {"version": "5", "huella_predicciones": None}, {"version": "6", "huella_predicciones": None}]
    assert grupos_reproducidos(versiones) == [["2", "3"]]


def test_motivo_de_una_decision_g6():
    log = ("2026-11-21T14:33:20.1Z [36;1m  echo \"::error::Rechazar una versión exige escribir el motivo.\"; exit 1[0m\n"
           "2026-11-21T14:33:31.5Z [ERROR] G6 exige una persona distinta de quien entrenó (jeffangeloss).\n")
    assert motivo_g6(log) == "G6 exige una persona distinta de quien entrenó (jeffangeloss)."
    assert motivo_g6("2026-11-23T10:00:00.0Z [G6] Versión 8 aprobada por compa y promovida a 'preproduccion'\n") == (
        "Versión 8 aprobada por compa y promovida a 'preproduccion'")
    assert motivo_g6("sin mensajes de G6") is None


def test_coma_decimal():
    assert coma(2.57) == "2,57"
    assert coma(0.9805) == "0,9805"
    assert coma(8) == "8"
    assert coma(None) == "sin dato"


def test_el_informe_cuenta_los_despliegues_sin_verificar_en_singular_y_plural():
    def desp(verificado):
        return {"verificado": verificado, "minutos_total": 3.0, "segundos_render": 90.0, "tipo": "nuevo",
                "inicio": "2026-11-22T17:30:22Z", "entorno": "staging", "version": 8, "imagen": "ghcr.io/u/api:v8",
                "ejecucion": 1, "url": "u"}

    def texto(*marcas):
        return documento("u/r", defaultdict(list), [desp(m) for m in marcas], [], "hoy")

    assert "sin verificación de la imagen" not in texto(True)
    assert "Queda fuera 1 despliegue sin verificación de la imagen |" in texto(True, False)
    assert "Quedan fuera 2 despliegues sin verificación de la imagen |" in texto(False, True, False)
    assert "| `v8` | no |" in texto(True, False)


def test_versiones_detenidas_dice_cuantas_y_cuales():
    from metricas_pipeline import texto_detenidas
    assert texto_detenidas([], 4) == "ninguna"
    assert texto_detenidas(["5"], 5) == "1 de 5 (versión 5)"
    assert texto_detenidas(["5", "6"], 6) == "2 de 6 (versiones 5 y 6)"
