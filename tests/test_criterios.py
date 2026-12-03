"""Criterios de recall, precisión, F1 y tasa de falsos positivos: función pura, G3, G6 y exportación."""
import ast
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from comun import ALIAS_PREPRODUCCION, cargar_params

import compuertas
import criterios
import exportar_modelo
from criterios import APROBADA, FALLA, evaluar_criterios

CFG = {"recall_phishing_min": 0.98, "precision_phishing_min": 0.995,
       "f1_phishing_min": 0.987, "tasa_fp_prueba_max": 0.004}

# Versión 4 en la prueba fija de 20 189 phishing y 26 970 legítimas.
V4 = {"recall_phishing": 0.980484, "precision_phishing": 0.998587, "f1_phishing": 0.989453,
      "vp_phishing_detectado": 19795, "fn_phishing_no_detectado": 394,
      "fp_legitima_bloqueada": 28, "vn_legitima_aceptada": 26942}


def fallan(resultado) -> set:
    return {c["nombre"] for c in resultado["criterios"] if not c["ok"]}


# ---------------------------------------------------------------- función pura
def test_version_4_aprueba_los_cuatro_criterios():
    r = evaluar_criterios(V4, CFG)
    assert r["decision"] == APROBADA and fallan(r) == set()
    assert [c["nombre"] for c in r["criterios"]] == [
        "recall_phishing", "precision_phishing", "f1_phishing", "tasa_fp_prueba"]
    tasa = r["criterios"][3]
    assert tasa["valor"] == pytest.approx(28 / (28 + 26942), abs=1e-6) and tasa["umbral"] == 0.004
    assert "recall de phishing 0.9805 >= 0.98" in r["motivo"]


def test_referencia_de_la_exposicion_01_aprueba():
    m = {"recall_phishing": 0.9940, "precision_phishing": 0.9990, "f1_phishing": 0.99649,
         "fp_legitima_bloqueada": 20, "vn_legitima_aceptada": 26950}
    assert evaluar_criterios(m, CFG)["decision"] == APROBADA


def test_umbral_005_de_la_curva_local_rechaza_por_precision_y_el_f1_pasa():
    # Recall 0.9937 y precisión 0.9805 en la prueba fija implican 127 FN y unos 399 FP.
    m = {"recall_phishing": 0.9937, "precision_phishing": 0.9805, "f1_phishing": 0.98705,
         "fn_phishing_no_detectado": 127, "fp_legitima_bloqueada": 399, "vn_legitima_aceptada": 26571}
    r = evaluar_criterios(m, CFG)
    assert r["decision"] == FALLA
    # Falla también la tasa de FP (399 / 26 970 = 0.0148), que depende del mismo FP que la precisión.
    assert fallan(r) == {"precision_phishing", "tasa_fp_prueba"}   # el F1 0.98705 pasa 0.987
    assert "precisión de phishing 0.9805 < 0.995" in r["motivo"]


def test_precision_0990_rechaza_solo_por_precision():
    m = {**V4, "precision_phishing": 0.990, "f1_phishing": 0.9902}
    r = evaluar_criterios(m, CFG)
    assert r["decision"] == FALLA and fallan(r) == {"precision_phishing"}


def test_tasa_de_fp_0005_rechaza_solo_por_la_tasa():
    m = {**V4, "fp_legitima_bloqueada": 5, "vn_legitima_aceptada": 995}
    r = evaluar_criterios(m, CFG)
    assert r["decision"] == FALLA and fallan(r) == {"tasa_fp_prueba"}
    assert "tasa de falsos positivos 0.0050 > 0.004" in r["motivo"]


def test_f1_bajo_rechaza_solo_por_f1():
    r = evaluar_criterios({**V4, "f1_phishing": 0.986}, CFG)
    assert r["decision"] == FALLA and fallan(r) == {"f1_phishing"}


def test_recall_bajo_rechaza_solo_por_recall():
    r = evaluar_criterios({**V4, "recall_phishing": 0.979}, CFG)
    assert r["decision"] == FALLA and fallan(r) == {"recall_phishing"}


def test_en_el_umbral_exacto_aprueba():
    m = {"recall_phishing": 0.98, "precision_phishing": 0.995, "f1_phishing": 0.987,
         "fp_legitima_bloqueada": 4, "vn_legitima_aceptada": 996}   # 4 / 1000 = 0.004
    assert evaluar_criterios(m, CFG)["decision"] == APROBADA


@pytest.mark.parametrize("ausente,criterio", [
    ("recall_phishing", "recall_phishing"), ("precision_phishing", "precision_phishing"),
    ("f1_phishing", "f1_phishing"), ("fp_legitima_bloqueada", "tasa_fp_prueba"),
    ("vn_legitima_aceptada", "tasa_fp_prueba")])
def test_metrica_ausente_rechaza_sin_excepcion(ausente, criterio):
    m = {k: v for k, v in V4.items() if k != ausente}
    r = evaluar_criterios(m, CFG)
    assert r["decision"] == FALLA and fallan(r) == {criterio}
    assert "falta la métrica" in r["motivo"]
    assert [c for c in r["criterios"] if c["nombre"] == criterio][0]["valor"] is None


def test_sin_metricas_o_con_valores_invalidos_rechaza_los_cuatro():
    for m in ({}, {k: float("nan") for k in V4}, {k: "0.99" for k in V4}):
        r = evaluar_criterios(m, CFG)
        assert r["decision"] == FALLA and len(fallan(r)) == 4


def test_matriz_sin_legitimas_no_divide_por_cero():
    r = evaluar_criterios({**V4, "fp_legitima_bloqueada": 0, "vn_legitima_aceptada": 0}, CFG)
    assert fallan(r) == {"tasa_fp_prueba"}


def test_meta_ausente_en_params_rechaza_con_motivo_legible():
    cfg = {k: v for k, v in CFG.items() if k != "f1_phishing_min"}
    r = evaluar_criterios(V4, cfg)
    assert r["decision"] == FALLA and fallan(r) == {"f1_phishing"}
    assert "falta compuertas.f1_phishing_min en params.yaml" in r["motivo"]


def test_params_trae_las_metas_y_la_version_4_las_cumple():
    cfg = cargar_params()["compuertas"]
    assert evaluar_criterios(V4, cfg)["decision"] == APROBADA


def test_decisiones_iguales_a_las_de_compuertas_y_criterios_solo_usa_la_biblioteca_estandar():
    assert (criterios.APROBADA, criterios.FALLA) == (compuertas.APROBADA, compuertas.FALLA)
    modulos = set()
    for nodo in ast.walk(ast.parse(Path(criterios.__file__).read_text(encoding="utf-8"))):
        if isinstance(nodo, ast.Import):
            modulos |= {a.name.split(".")[0] for a in nodo.names}
        elif isinstance(nodo, ast.ImportFrom):
            modulos.add(nodo.module.split(".")[0])
    assert modulos <= set(sys.stdlib_module_names), modulos


def test_importar_exportar_modelo_no_carga_compuertas():
    # El CD de producción instala solo requirements-servicio.lock: exportar_modelo no debe traer compuertas.py.
    import subprocess
    src = Path(exportar_modelo.__file__).parent
    codigo = (f"import sys; sys.path.insert(0, {str(src)!r}); import exportar_modelo; "
              "print('compuertas' in sys.modules)")
    salida = subprocess.run([sys.executable, "-c", codigo], capture_output=True, text=True, check=True)
    assert salida.stdout.strip().splitlines()[-1] == "False"


# ---------------------------------------------------------------- clientes falsos
def run_falso(metricas, tags=None):
    return SimpleNamespace(data=SimpleNamespace(
        metrics=metricas, tags={"entrenado_por": "ana", "origen": "ci", **(tags or {})}))


class ClienteFalso:
    """Registro y runs mínimos para aprobar() y la comprobación de exportar_modelo."""

    def __init__(self, metricas, tags=None):
        self.tags = {"compuertas_automaticas": "pendiente_G6", **(tags or {})}
        self.mv = SimpleNamespace(version="5", run_id="r", tags=self.tags)
        self.run = run_falso(metricas)
        self.alias = {}

    def get_model_version(self, nombre, version):
        return self.mv

    def get_model_version_by_alias(self, nombre, alias):
        raise KeyError(alias)

    def get_run(self, run_id):
        return self.run

    def set_model_version_tag(self, nombre, version, clave, valor):
        self.tags[clave] = valor

    def set_registered_model_alias(self, nombre, alias, version):
        self.alias[alias] = version


ARGS = SimpleNamespace(version="5", aprobador="Beto", exigir_ci=True, evidencia="")
PARAMS = {"compuertas": CFG}


# ---------------------------------------------------------------- G3
def test_g3_usa_los_criterios_y_conserva_su_forma():
    g3 = compuertas.compuerta_g3(ClienteFalso(V4), SimpleNamespace(run_id="r"), PARAMS)
    assert g3["decision"] == APROBADA and g3["valor"] == 0.980484 and g3["umbral"] == 0.98
    assert len(g3["criterios"]) == 4 and "recall de phishing" in g3["motivo"]


def test_g3_rechaza_por_precision_aunque_el_recall_pase():
    g3 = compuertas.compuerta_g3(ClienteFalso({**V4, "precision_phishing": 0.99}),
                                 SimpleNamespace(run_id="r"), PARAMS)
    assert g3["decision"] == FALLA and g3["valor"] == 0.980484
    assert "precisión de phishing" in g3["motivo"]


def test_g3_sin_la_metrica_de_recall_rechaza_sin_keyerror():
    g3 = compuertas.compuerta_g3(ClienteFalso({}), SimpleNamespace(run_id="r"), PARAMS)
    assert g3["decision"] == FALLA and g3["valor"] is None and g3["umbral"] == 0.98


# ---------------------------------------------------------------- G6
def test_aprobar_promueve_si_cumple_los_criterios(capsys):
    c = ClienteFalso(V4)
    compuertas.aprobar(ARGS, PARAMS, c, "m")
    assert c.tags["g6_decision"] == APROBADA and c.alias == {ALIAS_PREPRODUCCION: "5"}


def test_aprobar_se_niega_si_la_version_no_cumple_las_reglas_nuevas(capsys):
    c = ClienteFalso({**V4, "precision_phishing": 0.99})   # aprobada G3 con reglas viejas
    with pytest.raises(SystemExit):
        compuertas.aprobar(ARGS, PARAMS, c, "m")
    texto = capsys.readouterr().err
    assert "criterios vigentes de G3" in texto and "precisión de phishing 0.9900 < 0.995" in texto
    assert "g6_decision" not in c.tags and c.alias == {}   # no mueve el alias ni deja decisión


def test_aprobar_se_niega_si_el_run_no_tiene_metricas(capsys):
    c = ClienteFalso({})
    with pytest.raises(SystemExit):
        compuertas.aprobar(ARGS, PARAMS, c, "m")
    assert "falta la métrica" in capsys.readouterr().err and c.alias == {}


# ---------------------------------------------------------------- exportar_modelo
def test_exportar_acepta_version_aprobada_que_cumple():
    c = ClienteFalso(V4, {"g6_decision": APROBADA})
    assert exportar_modelo.motivo_no_exportable(c.mv, c.run, CFG) is None


def test_exportar_se_niega_sin_g6():
    c = ClienteFalso(V4)
    motivo = exportar_modelo.motivo_no_exportable(c.mv, c.run, CFG)
    assert "no está aprobada en G6" in motivo and "sin decisión" in motivo


def test_exportar_se_niega_si_g6_aprobo_pero_no_cumple_los_criterios():
    c = ClienteFalso({**V4, "f1_phishing": 0.98}, {"g6_decision": APROBADA})
    motivo = exportar_modelo.motivo_no_exportable(c.mv, c.run, CFG)
    assert "no cumple los criterios vigentes" in motivo and "F1 de phishing 0.9800 < 0.987" in motivo


def test_exportar_se_niega_con_run_sin_metricas_sin_excepcion():
    c = ClienteFalso({}, {"g6_decision": APROBADA})
    assert "falta la métrica" in exportar_modelo.motivo_no_exportable(c.mv, c.run, CFG)
