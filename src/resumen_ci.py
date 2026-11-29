"""Resumen de una corrida del pipeline para la página del workflow en GitHub Actions.

Lee resultados/entrenamiento.json, resultados/compuertas.json y data/huella.json y
escribe una tabla en Markdown con los datos, el commit, las métricas y las compuertas.
En GitHub Actions la agrega al resumen del job (GITHUB_STEP_SUMMARY); fuera de él la
imprime. Si las compuertas rechazan la versión, emite además un aviso en el registro.

Uso:  python src/resumen_ci.py
"""
import json
import os
from pathlib import Path

from comun import RAIZ


def leer_json(ruta: Path) -> dict:
    return json.loads(ruta.read_text(encoding="utf-8")) if ruta.exists() else {}


def construir_resumen(entrenamiento: dict, compuertas: dict, huella: dict, contexto: dict) -> str:
    """Arma el resumen en Markdown. Es una función pura para poder probarla sin archivos."""
    e, c = entrenamiento, compuertas
    decision = c.get("decision", "sin evaluar")
    lineas = [
        f"## Entrenamiento continuo: versión {e.get('version', '?')} de `{contexto.get('modelo', '')}`",
        "",
        f"**Decisión de las compuertas automáticas:** `{decision}`",
        "",
        "| Dato | Valor |",
        "|---|---|",
        f"| Commit | `{contexto.get('commit', '')[:7]}` |",
        f"| Entrenado por | {contexto.get('usuario', '')} |",
        f"| Huella SHA-256 de los datos | `{huella.get('sha256', '')[:16]}…` ({huella.get('filas', '?')} filas) |",
        f"| Corrida en MLflow | `{e.get('run_id', '')}` |",
        f"| Servidor de MLflow | {contexto.get('mlflow', 'local')} |",
        f"| Duración de la corrida | {e.get('duracion_corrida_s', '?')} s |",
        "",
        "| Métrica (phishing como clase positiva) | Valor |",
        "|---|---|",
        f"| Recall | {e.get('recall_phishing', 0):.4f} |",
        f"| Precisión | {e.get('precision_phishing', 0):.4f} |",
        f"| F1 | {e.get('f1_phishing', 0):.4f} |",
        f"| Phishing detectado / no detectado | {e.get('vp_phishing_detectado', '?')} / {e.get('fn_phishing_no_detectado', '?')} |",
        f"| Legítimas aceptadas / bloqueadas | {e.get('vn_legitima_aceptada', '?')} / {e.get('fp_legitima_bloqueada', '?')} |",
        "",
        "| Compuerta | Decisión | Motivo |",
        "|---|---|---|",
    ]
    for g in ("G3", "G4", "G5"):
        r = c.get(g, {})
        lineas.append(f"| {g} | {r.get('decision', '')} | {r.get('motivo', '')} |")
    lineas += ["", f"Linaje completo: **{c.get('linaje_completo', False)}**"
               + (f" (falta: {', '.join(c['linaje_faltante'])})" if c.get("linaje_faltante") else "")]
    if decision == "pendiente_G6":
        lineas += ["", "La versión queda como candidata. Solo pasa al servicio después de la "
                       "aprobación G6 de una persona distinta de quien entrenó."]
    elif decision == "rechazada":
        lineas += ["", "Motivos del rechazo: " + " | ".join(c.get("motivos_rechazo", []))]
    return "\n".join(lineas) + "\n"


def main():
    from comun import cargar_params, commit_git, mlflow_remoto, responsable

    entrenamiento = leer_json(RAIZ / "resultados" / "entrenamiento.json")
    compuertas = leer_json(RAIZ / "resultados" / "compuertas.json")
    huella = leer_json(RAIZ / "data" / "huella.json")
    contexto = {
        "modelo": cargar_params()["modelo"]["nombre_registro"],
        "commit": os.environ.get("GITHUB_SHA") or (commit_git()[0] or ""),
        "usuario": responsable(),
        "mlflow": mlflow_remoto() or "local (mlflow.db)",
    }
    texto = construir_resumen(entrenamiento, compuertas, huella, contexto)
    destino = os.environ.get("GITHUB_STEP_SUMMARY")
    if destino:
        with open(destino, "a", encoding="utf-8") as f:
            f.write(texto)
    else:
        print(texto)
    if compuertas.get("decision") == "rechazada":
        print("::warning title=Compuertas::La versión candidata fue rechazada: "
              + " | ".join(compuertas.get("motivos_rechazo", [])))


if __name__ == "__main__":
    main()
