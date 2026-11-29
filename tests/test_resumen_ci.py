"""Pruebas del resumen que el workflow de entrenamiento publica en GitHub Actions."""
from resumen_ci import construir_resumen

ENTRENAMIENTO = {"run_id": "abc123", "version": "2", "duracion_corrida_s": 30.5,
                 "recall_phishing": 0.993957, "precision_phishing": 0.999004, "f1_phishing": 0.996474,
                 "vp_phishing_detectado": 20067, "fn_phishing_no_detectado": 122,
                 "fp_legitima_bloqueada": 20, "vn_legitima_aceptada": 26950}
HUELLA = {"sha256": "a236549cd369cd80bd478ff8e1779cbf", "filas": 235795}
CONTEXTO = {"modelo": "clasificador-url-phishing", "commit": "faad515aaaa", "usuario": "jeffangeloss",
            "mlflow": "https://dagshub.com/u/r.mlflow"}


def compuertas(decision, motivos=()):
    g = {"decision": "aprobada", "motivo": "ok"}
    return {"G3": g, "G4": g, "G5": g, "decision": decision, "motivos_rechazo": list(motivos),
            "linaje_completo": True, "linaje_faltante": []}


def test_resumen_muestra_version_metricas_y_linaje():
    texto = construir_resumen(ENTRENAMIENTO, compuertas("pendiente_G6"), HUELLA, CONTEXTO)
    assert "versión 2" in texto
    assert "| Recall | 0.9940 |" in texto
    assert "`faad515`" in texto
    assert "aprobación G6" in texto


def test_resumen_explica_el_rechazo():
    texto = construir_resumen(ENTRENAMIENTO, compuertas("rechazada", ["G3: recall bajo"]), HUELLA, CONTEXTO)
    assert "Motivos del rechazo: G3: recall bajo" in texto


def test_resumen_no_falla_sin_resultados():
    assert "sin evaluar" in construir_resumen({}, {}, {}, {})
