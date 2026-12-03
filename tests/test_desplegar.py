"""Pruebas del despliegue en Render (sin red)."""
import http.client
import io
import json
import urllib.error
from urllib.parse import parse_qs, urlsplit

import pytest

import desplegar_render
from comun import estados_al_desplegar
from desplegar_render import Resultado, sirve_la_version, url_del_hook, verificar_servicio

HOOK = "https://api.render.com/deploy/srv-abc123?key=secreta"
IMAGEN = "ghcr.io/jeffangeloss/mlops-phishing-api:v8-41cafef"


def test_el_hook_lleva_la_imagen_codificada_y_conserva_la_clave():
    url = url_del_hook(HOOK, IMAGEN)
    q = parse_qs(urlsplit(url).query)
    assert q["key"] == ["secreta"]
    assert q["imgURL"] == [IMAGEN]
    assert "ghcr.io%2Fjeffangeloss%2Fmlops-phishing-api%3Av8-41cafef" in url


def test_el_hook_sin_parametros_usa_signo_de_pregunta():
    assert url_del_hook("https://api.render.com/deploy/srv-abc", IMAGEN).startswith(
        "https://api.render.com/deploy/srv-abc?imgURL=")


def test_solo_cuenta_como_desplegado_si_sirve_la_misma_version():
    assert sirve_la_version({"estado": "ok", "version_modelo": "8"}, "8")
    assert sirve_la_version({"estado": "ok", "version_modelo": 8}, "8")
    assert not sirve_la_version({"estado": "ok", "version_modelo": "7"}, "8")
    assert not sirve_la_version({"estado": "sin_modelo"}, "8")


def test_la_misma_version_de_una_imagen_anterior_no_cuenta_como_desplegada():
    # Render sigue sirviendo la imagen anterior mientras arranca la nueva (o si el despliegue
    # falla), y las dos pueden llevar la misma versión del modelo. Solo la marca de exportación
    # distingue la imagen que se acaba de construir.
    anterior = {"estado": "ok", "version_modelo": "8", "exportado_utc": "2026-11-21T17:33:17+00:00"}
    nueva = {"estado": "ok", "version_modelo": "8", "exportado_utc": "2026-11-21T23:34:30+00:00"}
    assert not sirve_la_version(anterior, "8", "2026-11-21T23:34:30+00:00")
    assert sirve_la_version(nueva, "8", "2026-11-21T23:34:30+00:00")


def test_despliegue_archiva_la_version_que_sale_de_produccion():
    assert estados_al_desplegar("2", "1", "2") == {"2": "produccion", "1": "archivada"}


def test_reversion_devuelve_a_preproduccion_la_version_que_sale():
    assert estados_al_desplegar("1", "2", "2") == {"1": "produccion", "2": "preproduccion"}


def test_redespliegue_y_primer_despliegue_solo_marcan_la_desplegada():
    assert estados_al_desplegar("1", "1", "2") == {"1": "produccion"}
    assert estados_al_desplegar(1, None, None) == {"1": "produccion"}


URL = "https://phishing-staging.onrender.com"
PREDICCION = {"clase": "legitima", "probabilidad_phishing": 0.02, "version_modelo": "8", "aviso": "Evaluación automatizada."}


def pedir_falso(predecir=(200, PREDICCION), metricas=(200, {}), deriva=(200, {"estado": "estable"})):
    """Función HTTP inyectable: responde por ruta y guarda las llamadas (ruta, cuerpo)."""
    respuestas = {"/predecir": predecir, "/metricas": metricas, "/deriva": deriva}
    llamadas = []

    def pedir(url, cuerpo=None):
        ruta = url.removeprefix(URL)
        llamadas.append((ruta, cuerpo))
        respuesta = respuestas[ruta]
        if isinstance(respuesta, Exception):
            raise respuesta
        return respuesta

    pedir.llamadas = llamadas
    return pedir


def test_el_servicio_correcto_no_tiene_problemas_y_predice_una_sola_vez():
    pedir = pedir_falso()
    assert verificar_servicio(URL + "/", "8", True, pedir=pedir) == Resultado([], [])
    assert pedir.llamadas == [("/predecir", {"url": desplegar_render.URL_SONDA}), ("/metricas", None), ("/deriva", None)]


@pytest.mark.parametrize("clave", ["clase", "probabilidad_phishing", "aviso", "version_modelo"])
def test_la_prediccion_sin_una_clave_es_un_problema(clave):
    cuerpo = {k: v for k, v in PREDICCION.items() if k != clave}
    r = verificar_servicio(URL, "8", pedir=pedir_falso(predecir=(200, cuerpo)))
    assert len(r.problemas) == 1 and "/predecir" in r.problemas[0] and clave in r.problemas[0]


def test_la_prediccion_de_otra_version_es_un_problema():
    r = verificar_servicio(URL, "9", pedir=pedir_falso())
    assert len(r.problemas) == 1 and "versión 8" in r.problemas[0] and "9" in r.problemas[0]


@pytest.mark.parametrize("predecir", [(500, {}), (429, {}), urllib.error.URLError("sin red")])
def test_predecir_con_error_es_un_problema(predecir):
    r = verificar_servicio(URL, "8", pedir=pedir_falso(predecir=predecir))
    assert len(r.problemas) == 1 and "/predecir" in r.problemas[0]


@pytest.mark.parametrize("metricas", [(500, {}), (404, {}), TimeoutError("lento")])
def test_metricas_con_error_es_un_problema(metricas):
    r = verificar_servicio(URL, "8", pedir=pedir_falso(metricas=metricas))
    assert len(r.problemas) == 1 and "/metricas" in r.problemas[0]


@pytest.mark.parametrize("exigir", [True, False])
@pytest.mark.parametrize("estado", ["estable", "revision", "alerta", "muestra_insuficiente", "sin_muestras"])
def test_los_estados_que_miden_la_deriva_siempre_se_aceptan(estado, exigir):
    r = verificar_servicio(URL, "8", exigir, pedir=pedir_falso(deriva=(200, {"estado": estado})))
    assert r == Resultado([], [])


@pytest.mark.parametrize("estado", ["sin_referencia", "desactivada", "indisponible", "otro", None])
def test_sin_medicion_de_deriva_falla_si_se_exige(estado):
    r = verificar_servicio(URL, "8", True, pedir=pedir_falso(deriva=(200, {"estado": estado})))
    assert len(r.problemas) == 1 and "/deriva" in r.problemas[0] and r.avisos == []


@pytest.mark.parametrize("estado", ["sin_referencia", "desactivada", "indisponible", "otro", None])
def test_sin_medicion_de_deriva_es_solo_aviso_si_no_se_exige(estado):
    r = verificar_servicio(URL, "8", False, pedir=pedir_falso(deriva=(200, {"estado": estado})))
    assert r.problemas == [] and len(r.avisos) == 1 and "/deriva" in r.avisos[0]


@pytest.mark.parametrize("deriva", [(404, {}), (500, {}), urllib.error.URLError("sin red")])
def test_deriva_ausente_o_con_error_sigue_la_regla_de_exigir(deriva):
    exigida = verificar_servicio(URL, "8", True, pedir=pedir_falso(deriva=deriva))
    assert len(exigida.problemas) == 1 and "/deriva" in exigida.problemas[0] and exigida.avisos == []
    opcional = verificar_servicio(URL, "8", False, pedir=pedir_falso(deriva=deriva))
    assert opcional.problemas == [] and len(opcional.avisos) == 1


def test_los_problemas_de_predecir_y_metricas_no_se_relajan_sin_exigir_deriva():
    r = verificar_servicio(URL, "8", False, pedir=pedir_falso(predecir=(500, {}), metricas=(500, {})))
    assert len(r.problemas) == 2


def preparar_main(monkeypatch, tmp_path, resultado):
    monkeypatch.setenv("RENDER_HOOK", HOOK)
    monkeypatch.setenv("RENDER_URL", URL)
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "resumen.md"))
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    monkeypatch.setattr(desplegar_render, "disparar", lambda hook, imagen: 200)
    monkeypatch.setattr(desplegar_render, "esperar_version", lambda *a, **k: {"version_modelo": "8"})
    llamadas = []

    def falso(url, version, exigir, pedir=None):
        llamadas.append((url, version, exigir))
        return resultado

    monkeypatch.setattr(desplegar_render, "verificar_servicio", falso)
    return llamadas


ARGS = ["--imagen", IMAGEN, "--version", "8", "--exportado", "2026-11-21T23:34:30+00:00"]


def test_main_termina_con_error_si_la_verificacion_encuentra_problemas(monkeypatch, tmp_path, capsys):
    llamadas = preparar_main(monkeypatch, tmp_path, Resultado(["/metricas: HTTP 500; se esperaba 200."], []))
    with pytest.raises(SystemExit) as salida:
        desplegar_render.main(ARGS)
    assert salida.value.code == 1
    assert "::error::/metricas: HTTP 500" in capsys.readouterr().out
    assert "/metricas: HTTP 500" in (tmp_path / "resumen.md").read_text(encoding="utf-8")
    assert llamadas == [(URL, "8", True)]


def test_main_termina_bien_y_pasa_no_exigir_deriva_con_solo_avisos(monkeypatch, tmp_path, capsys):
    llamadas = preparar_main(monkeypatch, tmp_path, Resultado([], ["/deriva: HTTP 404; se esperaba 200."]))
    desplegar_render.main(ARGS + ["--no-exigir-deriva"])
    assert "::warning::/deriva: HTTP 404" in capsys.readouterr().out
    assert llamadas == [(URL, "8", False)]


@pytest.mark.parametrize("error", [ValueError("cuerpo no JSON"), UnicodeDecodeError("utf-8", b"\xc3", 0, 1, "inválido"),
                                   http.client.IncompleteRead(b"")])
def test_un_cuerpo_ilegible_es_un_problema_y_no_rompe_la_verificacion(error):
    r = verificar_servicio(URL, "8", pedir=pedir_falso(predecir=error))
    assert len(r.problemas) == 1 and "/predecir" in r.problemas[0] and "no responde" in r.problemas[0]


def test_pedir_json_marca_la_sonda_para_que_no_cuente_en_la_deriva(monkeypatch):
    vistas = []

    class Respuesta(io.BytesIO):
        status = 200

    def urlopen(req, timeout):
        vistas.append(req)
        return Respuesta(json.dumps(PREDICCION).encode())

    monkeypatch.setattr(desplegar_render.urllib.request, "urlopen", urlopen)
    assert desplegar_render.pedir_json(URL + "/predecir", {"url": desplegar_render.URL_SONDA}) == (200, PREDICCION)
    assert desplegar_render.pedir_json(URL + "/deriva")[0] == 200
    assert [r.get_method() for r in vistas] == ["POST", "GET"]
    assert all(r.get_header("X-sonda") == "cd" for r in vistas)
