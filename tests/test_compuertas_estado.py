"""Pruebas del estado de una versión tras evaluar, rechazar y aprobar, con un cliente falso y sin red."""
import json
from types import SimpleNamespace

import pytest
from comun import ALIAS_CANDIDATA
from compuertas import (FALLA, aplicar_cambios_tras_evaluar, aprobar, cambios_tras_evaluar,
                        quitar_alias_candidata, rechazar)


class ClienteFalso:
    """Registro de modelos mínimo: etiquetas por versión y alias, con el registro de llamadas."""

    def __init__(self, tags=None, alias=None):
        self.tags = dict(tags or {})
        self.alias = dict(alias or {})
        self.versiones = {"3": SimpleNamespace(version="3", run_id="r", tags=self.tags)}

    def get_model_version(self, nombre, version):
        return self.versiones[str(version)]

    def get_model_version_by_alias(self, nombre, alias):
        if alias not in self.alias:
            raise KeyError(alias)
        return self.versiones[self.alias[alias]]

    def set_model_version_tag(self, nombre, version, clave, valor):
        self.tags[clave] = valor

    def delete_model_version_tag(self, nombre, version, clave):
        self.tags.pop(clave, None)

    def delete_registered_model_alias(self, nombre, alias):
        del self.alias[alias]

    def set_registered_model_alias(self, nombre, alias, version):
        self.alias[alias] = str(version)


MV = SimpleNamespace(version="3")


# ---------------------------------------------------------------- decisión pura
def test_g6_firme_no_toca_estado_ni_motivo_y_quita_candidata():
    esperado = {"estado": None, "motivo_rechazo": None, "quitar_candidata": True}
    assert cambios_tras_evaluar([], FALLA, FALLA) == esperado
    assert cambios_tras_evaluar(["G3: bajo"], FALLA, FALLA) == esperado


def test_rechazo_automatico_marca_rechazada_y_quita_candidata():
    assert cambios_tras_evaluar(["G3: a", "G5: b"], "candidata", None) == {
        "estado": FALLA, "motivo_rechazo": "G3: a | G5: b", "quitar_candidata": True}


def test_rechazo_automatico_que_ahora_pasa_vuelve_a_candidata_sin_alias():
    assert cambios_tras_evaluar([], FALLA, None) == {
        "estado": "candidata", "motivo_rechazo": False, "quitar_candidata": False}


def test_sin_rechazos_ni_rechazo_previo_no_cambia_nada():
    esperado = {"estado": None, "motivo_rechazo": None, "quitar_candidata": False}
    assert cambios_tras_evaluar([], "candidata", None) == esperado
    assert cambios_tras_evaluar([], None, None) == esperado
    assert cambios_tras_evaluar([], "preproduccion", "aprobada") == esperado


# ---------------------------------------------------------------- aplicar en el registro
def test_alias_candidata_solo_se_quita_si_apunta_a_esa_version():
    otra = ClienteFalso(alias={ALIAS_CANDIDATA: "4"})
    otra.versiones["4"] = SimpleNamespace(version="4", tags={})
    assert quitar_alias_candidata(otra, "m", MV) is False
    assert otra.alias == {ALIAS_CANDIDATA: "4"}
    assert quitar_alias_candidata(ClienteFalso(), "m", MV) is False   # sin alias


def test_rechazo_automatico_quita_alias_y_etiqueta_rechazada():
    c = ClienteFalso(tags={"estado": "candidata"}, alias={ALIAS_CANDIDATA: "3"})
    cambios = cambios_tras_evaluar(["G4: bloquea"], "candidata", None)
    assert aplicar_cambios_tras_evaluar(c, "m", MV, cambios) is True
    assert c.tags["estado"] == FALLA and c.tags["motivo_rechazo"] == "G4: bloquea"
    assert ALIAS_CANDIDATA not in c.alias


def test_reconsiderar_rechazo_automatico_borra_motivo_y_no_devuelve_alias():
    c = ClienteFalso(tags={"estado": FALLA, "motivo_rechazo": "G3: bajo"})
    cambios = cambios_tras_evaluar([], FALLA, None)
    assert aplicar_cambios_tras_evaluar(c, "m", MV, cambios) is False
    assert c.tags["estado"] == "candidata" and "motivo_rechazo" not in c.tags
    assert c.alias == {}


def test_evaluar_de_nuevo_no_revierte_un_rechazo_de_g6():
    c = ClienteFalso(tags={"estado": FALLA, "motivo_rechazo": "G6: falso negativo", "g6_decision": FALLA},
                     alias={ALIAS_CANDIDATA: "3"})
    cambios = cambios_tras_evaluar([], c.tags["estado"], c.tags["g6_decision"])
    assert aplicar_cambios_tras_evaluar(c, "m", MV, cambios) is True
    assert c.tags["estado"] == FALLA and c.tags["motivo_rechazo"] == "G6: falso negativo"
    assert ALIAS_CANDIDATA not in c.alias


# ---------------------------------------------------------------- comandos
def test_rechazar_g6_quita_el_alias_candidata():
    c = ClienteFalso(alias={ALIAS_CANDIDATA: "3"})
    args = SimpleNamespace(version="3", aprobador="Ana", motivo="mala", evidencia="")
    rechazar(args, {}, c, "m")
    assert c.tags["g6_decision"] == FALLA and c.tags["estado"] == FALLA
    assert c.tags["motivo_rechazo"] == "G6: mala"
    assert ALIAS_CANDIDATA not in c.alias


def test_aprobar_distingue_rechazo_g6_del_automatico(capsys):
    base = {"compuertas_automaticas": "pendiente_G6", "estado": FALLA, "motivo_rechazo": "x"}
    args = SimpleNamespace(version="3", aprobador="Ana", exigir_ci=False, evidencia="")

    with pytest.raises(SystemExit):
        aprobar(args, {}, ClienteFalso(tags={**base, "g6_decision": FALLA}), "m")
    g6 = capsys.readouterr()
    texto = g6.out + g6.err
    assert "rechazada en G6" in texto and "no se revierte" in texto and "evaluar" not in texto

    with pytest.raises(SystemExit):
        aprobar(args, {}, ClienteFalso(tags=base), "m")
    auto = capsys.readouterr()
    assert "evaluar --version 3" in auto.out + auto.err


# ---------------------------------------------------------------- evaluar completo, sin modelo
def _evaluar(monkeypatch, tmp_path, c, g3="aprobada", args=None):
    """Corre evaluar() con G3 a G5, el modelo y el linaje sustituidos; devuelve la salida."""
    import compuertas
    monkeypatch.setattr(compuertas.mlflow.sklearn, "load_model", lambda uri: None)
    monkeypatch.setattr(compuertas, "compuerta_g3", lambda *a: {"decision": g3, "motivo": "g3"})
    monkeypatch.setattr(compuertas, "compuerta_g4", lambda *a: {"decision": "aprobada", "motivo": "g4"})
    monkeypatch.setattr(compuertas, "compuerta_g5", lambda *a: {"decision": "no_aplica", "motivo": "g5"})
    monkeypatch.setattr(compuertas, "linaje_completo", lambda *a: (True, []))
    monkeypatch.setattr(compuertas, "SALIDA", tmp_path / "compuertas.json")
    args = args or SimpleNamespace(version="3")
    compuertas.evaluar(args, {"compuertas": {"exigir_g4": True}}, c, "m")


def test_evaluar_mantiene_rechazo_g6_y_no_sugiere_aprobar(monkeypatch, tmp_path, capsys):
    c = ClienteFalso(tags={"estado": FALLA, "motivo_rechazo": "G6: mala", "g6_decision": FALLA},
                     alias={ALIAS_CANDIDATA: "3"})
    _evaluar(monkeypatch, tmp_path, c)
    salida = capsys.readouterr().out
    assert c.tags["estado"] == FALLA and c.tags["motivo_rechazo"] == "G6: mala"
    assert c.tags["compuertas_automaticas"] == "pendiente_G6"
    assert ALIAS_CANDIDATA not in c.alias
    assert "rechazo de G6 se mantiene" in salida and "Se quitó el alias" in salida
    assert "Siguiente paso" not in salida


def test_evaluar_rechazo_automatico_quita_alias_y_lo_dice(monkeypatch, tmp_path, capsys):
    c = ClienteFalso(tags={"estado": "candidata"}, alias={ALIAS_CANDIDATA: "3"})
    _evaluar(monkeypatch, tmp_path, c, g3=FALLA)
    salida = capsys.readouterr().out
    assert c.tags["estado"] == FALLA and c.tags["motivo_rechazo"] == "G3: g3"
    assert ALIAS_CANDIDATA not in c.alias and "Se quitó el alias" in salida


@pytest.mark.parametrize("g3", ["aprobada", FALLA])
def test_evaluar_la_corrida_publica_el_alias_solo_si_pasa(monkeypatch, tmp_path, g3):
    import compuertas

    cliente = ClienteFalso(tags={"estado": "pendiente_evaluacion"}, alias={ALIAS_CANDIDATA: "2"})
    cliente.versiones["2"] = SimpleNamespace(version="2", run_id="anterior", tags={})
    entrenamiento = tmp_path / "entrenamiento.json"
    entrenamiento.write_text(json.dumps({"version": "3", "run_id": "r"}))
    monkeypatch.setattr(compuertas, "RESULTADO_ENTRENAMIENTO", entrenamiento)

    args = SimpleNamespace(version=None, desde_entrenamiento=True)
    _evaluar(monkeypatch, tmp_path, cliente, g3=g3, args=args)

    pasa = g3 == "aprobada"
    assert cliente.tags["estado"] == ("candidata" if pasa else FALLA)
    assert cliente.alias[ALIAS_CANDIDATA] == ("3" if pasa else "2")


def test_evaluar_la_corrida_rechaza_un_run_de_otro_registro(monkeypatch, tmp_path, capsys):
    import compuertas

    cliente = ClienteFalso(tags={"estado": "pendiente_evaluacion"})
    entrenamiento = tmp_path / "entrenamiento.json"
    entrenamiento.write_text(json.dumps({"version": "3", "run_id": "otro"}))
    monkeypatch.setattr(compuertas, "RESULTADO_ENTRENAMIENTO", entrenamiento)

    args = SimpleNamespace(version=None, desde_entrenamiento=True)
    with pytest.raises(SystemExit) as salida:
        _evaluar(monkeypatch, tmp_path, cliente, args=args)
    assert salida.value.code == 1
    assert "no corresponde a la corrida" in capsys.readouterr().err
    assert cliente.alias == {}
