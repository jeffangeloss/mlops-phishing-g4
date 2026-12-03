"""Pruebas de la huella contra DVC: el md5 del CSV debe coincidir con el que registra su .dvc.

Es la comprobación que G1 hace cuando alguien copia el CSV a mano: si los bytes cambian, el md5
deja de coincidir con el del archivo .dvc versionado junto al CSV.
"""
import hashlib
import re

from comun import RAIZ, md5_archivo, md5_registrado_dvc
from datos import verificar_huella_dvc

CSV_REAL = RAIZ / "data" / "raw" / "PhiUSIIL_Phishing_URL_Dataset.csv"
REGLA = "huella igual a la registrada en DVC"


def escribir_dvc(csv, md5):
    csv.with_name(csv.name + ".dvc").write_text(
        f"outs:\n- md5: {md5}\n  size: 1\n  hash: md5\n  path: {csv.name}\n", encoding="utf-8")


def test_md5_archivo_de_un_archivo_conocido(tmp_path):
    ruta = tmp_path / "datos.csv"
    ruta.write_bytes(b"hola")
    assert md5_archivo(ruta) == hashlib.md5(b"hola").hexdigest() == "4d186321c1a7f0f354b297e8914ab240"


def test_md5_archivo_lee_por_bloques(tmp_path):
    ruta = tmp_path / "grande.csv"
    contenido = b"x" * ((1 << 20) + 5)  # pasa de un bloque
    ruta.write_bytes(contenido)
    assert md5_archivo(ruta) == hashlib.md5(contenido).hexdigest()


def test_md5_registrado_dvc_lee_el_md5_del_dvc(tmp_path):
    csv = tmp_path / "datos.csv"
    escribir_dvc(csv, "769ba530b3629c4c2f9896abf642aefa")
    assert md5_registrado_dvc(csv) == "769ba530b3629c4c2f9896abf642aefa"


def test_md5_registrado_dvc_none_sin_dvc(tmp_path):
    assert md5_registrado_dvc(tmp_path / "datos.csv") is None


def test_md5_registrado_dvc_none_si_el_dvc_no_trae_md5(tmp_path):
    csv = tmp_path / "datos.csv"
    (tmp_path / "datos.csv.dvc").write_text("outs:\n- path: datos.csv\n", encoding="utf-8")
    assert md5_registrado_dvc(csv) is None


def test_dvc_real_del_repo_tiene_md5_de_32_hex():
    md5 = md5_registrado_dvc(CSV_REAL)  # solo lee el .dvc, no abre el CSV
    assert md5 is not None and re.fullmatch(r"[0-9a-f]{32}", md5)


def test_regla_g1_aprueba_si_la_huella_coincide(tmp_path):
    csv = tmp_path / "datos.csv"
    csv.write_bytes(b"hola")
    escribir_dvc(csv, hashlib.md5(b"hola").hexdigest())
    r = verificar_huella_dvc(csv, REGLA)
    assert r["regla"] == REGLA and r["ok"] is True


def test_regla_g1_falla_si_el_csv_cambio_y_muestra_12_caracteres(tmp_path):
    csv = tmp_path / "datos.csv"
    csv.write_bytes(b"hola")
    escribir_dvc(csv, hashlib.md5(b"otro contenido").hexdigest())
    r = verificar_huella_dvc(csv, REGLA)
    assert r["ok"] is False
    assert hashlib.md5(b"hola").hexdigest()[:12] in r["detalle"]
    assert hashlib.md5(b"otro contenido").hexdigest()[:12] in r["detalle"]


def test_regla_g1_falla_sin_dvc(tmp_path):
    csv = tmp_path / "datos.csv"
    csv.write_bytes(b"hola")
    r = verificar_huella_dvc(csv, REGLA)
    assert r["ok"] is False and r["detalle"] == "no existe datos.csv.dvc"


def test_md5_registrado_dvc_none_si_el_dvc_no_es_yaml_valido(tmp_path):
    csv = tmp_path / "datos.csv"
    (tmp_path / "datos.csv.dvc").write_text("outs: [md5: {\n", encoding="utf-8")
    assert md5_registrado_dvc(csv) is None


def test_regla_g1_falla_si_el_dvc_no_trae_md5(tmp_path):
    csv = tmp_path / "datos.csv"
    csv.write_bytes(b"hola")
    (tmp_path / "datos.csv.dvc").write_text("outs:\n- path: datos.csv\n", encoding="utf-8")
    r = verificar_huella_dvc(csv, REGLA)
    assert r["ok"] is False and r["detalle"] == "datos.csv.dvc no trae md5"
