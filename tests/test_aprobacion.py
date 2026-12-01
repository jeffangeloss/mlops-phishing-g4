"""Pruebas de las reglas de la compuerta G6 (aprobación humana) y del origen de la corrida."""
from comun import estados_al_aprobar, origen_ejecucion
from compuertas import motivo_no_aprobable


def test_quien_entrena_no_aprueba_su_modelo():
    motivo = motivo_no_aprobable("jeffangeloss", "ci", "JeffAngeloss ", exigir_ci=True)
    assert motivo and "distinta" in motivo


def test_otra_persona_aprueba_version_del_ci():
    assert motivo_no_aprobable("jeffangeloss", "ci", "companero", exigir_ci=True) is None


def test_version_local_no_se_aprueba_desde_el_workflow():
    # Cierra el hueco de identidad: "Jefferson Sanchez" (local) frente a "jeffangeloss" (GitHub).
    motivo = motivo_no_aprobable("Jefferson Sanchez", "local", "jeffangeloss", exigir_ci=True)
    assert motivo and "CI" in motivo


def test_version_sin_origen_no_se_aprueba_desde_el_workflow():
    assert motivo_no_aprobable("alguien", "", "otra", exigir_ci=True) is not None


def test_por_terminal_sin_exigir_ci_basta_otra_persona():
    assert motivo_no_aprobable("Jefferson Sanchez", "local", "Otra Persona", exigir_ci=False) is None


def test_aprobador_vacio_se_rechaza():
    assert motivo_no_aprobable("jeffangeloss", "ci", "  ", exigir_ci=True) is not None


def test_origen_local_fuera_de_github_actions(monkeypatch):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    assert origen_ejecucion() == {"origen": "local"}


def test_origen_ci_con_enlace_a_la_ejecucion(monkeypatch):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("GITHUB_SERVER_URL", "https://github.com")
    monkeypatch.setenv("GITHUB_REPOSITORY", "u/r")
    monkeypatch.setenv("GITHUB_RUN_ID", "42")
    o = origen_ejecucion()
    assert o["origen"] == "ci"
    assert o["github_run_url"] == "https://github.com/u/r/actions/runs/42"


def test_g6_archiva_la_anterior_pero_no_la_de_produccion():
    # Flujo normal: la versión 1 sirve producción y G6 aprueba la 2.
    assert estados_al_aprobar("2", "1", "1") == {"2": "preproduccion"}
    # Sin producción, la que deja el alias "preproduccion" queda archivada.
    assert estados_al_aprobar("3", "2", None) == {"3": "preproduccion", "2": "archivada"}


def test_g6_de_nuevo_a_la_version_de_produccion_tras_una_reversion():
    assert estados_al_aprobar("1", "2", "1") == {"1": "produccion", "2": "archivada"}
