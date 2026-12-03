"""Exporta una versión del registro de modelos a una carpeta local para empaquetarla en la imagen.

Descarga del registro (DagsHub o local) la versión que indica el alias o el número y escribe,
junto al modelo, el archivo version.json con su linaje: versión, huella de datos, commit,
umbral de decisión y decisiones de las compuertas. El servicio lee ese archivo y lo muestra
en /salud, de modo que la imagen siempre declara qué modelo lleva.

Con --exigir-aprobacion (lo usa el despliegue), solo exporta versiones aprobadas en G6 que
además cumplen hoy los criterios de recall, precisión, F1 y tasa de falsos positivos (criterios.py),
medidos con las métricas de su run.
Con --exigir-compuertas (staging), exige un resultado favorable de G3 a G5 y descarta rechazos de G6.

Uso:
  python src/exportar_modelo.py --alias candidata --destino modelo
  python src/exportar_modelo.py --alias preproduccion --destino modelo --exigir-aprobacion
  python src/exportar_modelo.py --version 8 --destino modelo
"""
import argparse
import shutil
from datetime import datetime, timezone
from pathlib import Path

from comun import RAIZ, cargar_params, configurar_mlflow, escribir_json, salir_con_error, version_con_alias
from criterios import APROBADA, evaluar_criterios

import mlflow  # después de comun, que configura variables de entorno de MLflow


def metadatos_de_version(mv, run, alias: str | None) -> dict:
    """Linaje de la versión que viaja dentro de la imagen (version.json)."""
    t = mv.tags
    return {
        "modelo": mv.name,
        "version": str(mv.version),
        "alias": alias,
        "estado": t.get("estado"),
        "umbral_decision": float(t.get("umbral_decision", run.data.params.get("umbral_decision", 0.5))),
        "huella_datos_sha256": t.get("huella_datos_sha256"),
        "commit": t.get("commit"),
        "origen": t.get("origen"),
        "compuertas_automaticas": t.get("compuertas_automaticas"),
        "g6_decision": t.get("g6_decision"),
        "g6_aprobado_por": t.get("g6_aprobado_por"),
        "run_id": mv.run_id,
        "exportado_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


def motivo_no_exportable(mv, run, cfg: dict) -> str | None:
    """Motivo por el que una versión no se exporta con --exigir-aprobacion, o None si se exporta."""
    if mv.tags.get("g6_decision") != APROBADA:
        return (f"La versión {mv.version} no está aprobada en G6 "
                f"(g6_decision: {mv.tags.get('g6_decision', 'sin decisión')}); no se despliega.")
    criterios = evaluar_criterios(run.data.metrics, cfg)
    if criterios["decision"] != APROBADA:
        return (f"La versión {mv.version} no cumple los criterios vigentes de aceptación: "
                f"{criterios['motivo']}; no se despliega.")
    return None


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    grupo = ap.add_mutually_exclusive_group(required=True)
    grupo.add_argument("--alias", help="alias del registro, por ejemplo candidata o preproduccion")
    grupo.add_argument("--version", help="número de versión del registro")
    ap.add_argument("--destino", default="modelo", help="carpeta de salida (se reemplaza)")
    control = ap.add_mutually_exclusive_group()
    control.add_argument("--exigir-aprobacion", action="store_true",
                         help="exige G6 y los criterios vigentes de G3 (producción)")
    control.add_argument("--exigir-compuertas", action="store_true",
                         help="exige G3 a G5 y descarta rechazos de G6 (staging)")
    args = ap.parse_args()

    params = cargar_params()
    cliente = configurar_mlflow(params)
    nombre = params["modelo"]["nombre_registro"]
    if args.alias:
        mv = version_con_alias(cliente, nombre, args.alias)
        if mv is None:
            salir_con_error(f"No hay ninguna versión con el alias '{args.alias}'.")
    else:
        try:
            mv = cliente.get_model_version(nombre, str(args.version))
        except Exception:
            salir_con_error(f"No existe la versión {args.version} de '{nombre}'.")
    if args.exigir_aprobacion:
        motivo = motivo_no_exportable(mv, cliente.get_run(mv.run_id), params["compuertas"])
        if motivo:
            salir_con_error(motivo)
    if args.exigir_compuertas:
        if mv.tags.get("g6_decision") == "rechazada":
            salir_con_error(f"La versión {mv.version} fue rechazada en G6 y no se exporta a staging.")
        if mv.tags.get("compuertas_automaticas") != "pendiente_G6" or mv.tags.get("estado") == "rechazada":
            salir_con_error(f"La versión {mv.version} no tiene un resultado favorable de G3 a G5 "
                            "y no se exporta a staging.")

    destino = Path(args.destino)
    destino = destino if destino.is_absolute() else RAIZ / destino
    if destino.exists():
        shutil.rmtree(destino)
    destino.parent.mkdir(parents=True, exist_ok=True)
    mlflow.artifacts.download_artifacts(artifact_uri=f"models:/{nombre}/{mv.version}", dst_path=str(destino))
    meta = metadatos_de_version(mv, cliente.get_run(mv.run_id), args.alias)
    escribir_json(destino / "version.json", meta)
    print(f"[exportar] Versión {mv.version} de '{nombre}' en {destino.relative_to(RAIZ)} "
          f"(umbral {meta['umbral_decision']}, compuertas {meta['compuertas_automaticas']}, G6 {meta['g6_decision']})")


if __name__ == "__main__":
    main()
