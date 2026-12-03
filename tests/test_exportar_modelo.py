"""Comprueba el control de staging por las dos entradas del exportador, sin red."""
import sys
from types import SimpleNamespace

import pytest

import exportar_modelo


@pytest.mark.parametrize("selector", [("--version", "3"), ("--alias", "candidata")])
@pytest.mark.parametrize(
    "tags, permitido",
    [
        ({}, False),
        ({"compuertas_automaticas": "rechazada"}, False),
        ({"compuertas_automaticas": "pendiente_G6", "g6_decision": "rechazada"}, False),
        ({"compuertas_automaticas": "pendiente_G6"}, True),
    ],
)
def test_exportacion_a_staging(monkeypatch, tmp_path, capsys, selector, tags, permitido):
    version = SimpleNamespace(name="m", version="3", run_id="r", tags=tags)
    run = SimpleNamespace(data=SimpleNamespace(params={}))
    cliente = SimpleNamespace(
        get_model_version=lambda nombre, numero: version,
        get_model_version_by_alias=lambda nombre, alias: version,
        get_run=lambda run_id: run,
    )
    monkeypatch.setattr(exportar_modelo, "cargar_params", lambda: {"modelo": {"nombre_registro": "m"}})
    monkeypatch.setattr(exportar_modelo, "configurar_mlflow", lambda params: cliente)
    monkeypatch.setattr(exportar_modelo, "RAIZ", tmp_path)
    destino = tmp_path / "modelo"
    destino.mkdir()
    anterior = destino / "modelo-anterior"
    anterior.touch()
    descargas = []

    def descargar(*, artifact_uri, dst_path):
        descargas.append(artifact_uri)
        destino.mkdir()

    monkeypatch.setattr(exportar_modelo.mlflow.artifacts, "download_artifacts", descargar)
    monkeypatch.setattr(sys, "argv", ["exportar_modelo.py", *selector, "--exigir-compuertas"])
    if permitido:
        exportar_modelo.main()
        assert descargas == ["models:/m/3"]
        assert (destino / "version.json").is_file()
    else:
        with pytest.raises(SystemExit) as salida:
            exportar_modelo.main()
        assert salida.value.code == 1
        assert "no se exporta a staging" in capsys.readouterr().err
        assert not descargas
        assert anterior.is_file()
