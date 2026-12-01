"""Etapa 3 del pipeline: compuertas de calidad G3, G4 y G5 y aprobación humana G6.

Sigue la Figura 7 del informe:
  G3  recall de phishing en la prueba original >= compuertas.recall_phishing_min (params.yaml).
  G4  tasa de URL legítimas bloqueadas en el conjunto fuera de distribución
      <= compuertas.legitimas_bloqueadas_max (params.yaml).
      Solo si existe data/fuera_distribucion.csv (columnas URL y label); si no existe se marca
      "no_evaluada" (el kit no inventa ese conjunto).
  G5  la candidata no tiene menos recall de phishing que la versión vigente
      (la que lleva el alias "preproduccion"), medidas ambas en la misma prueba.
  G6  aprobación explícita de una persona distinta de quien entrenó. Solo después
      de G6 la versión pasa a "preproduccion", que es la que carga el servicio.

Cada decisión, de aprobación o de rechazo, queda como etiqueta de la versión en
el registro de modelos, con su motivo.

Uso:
  python src/compuertas.py evaluar [--version N]        (G3, G4, G5; la usa DVC)
  python src/compuertas.py aprobar --version N --aprobador "Nombre Apellido"   (G6)
  python src/compuertas.py rechazar --version N --aprobador "Nombre" --motivo "texto"
  python src/compuertas.py estado                        (lista versiones y decisiones)
"""
import argparse
import json
from datetime import datetime, timezone

import pandas as pd
from comun import (ALIAS_CANDIDATA, ALIAS_PREPRODUCCION, ALIAS_PRODUCCION, RAIZ, cargar_contrato,
                   cargar_params, configurar_mlflow, escribir_json, estados_al_aprobar, leer_datos,
                   linaje_completo, metricas_phishing, particionar, salir_con_error, version_con_alias)

import mlflow.sklearn  # después de comun, que configura variables de entorno de MLflow

SALIDA = RAIZ / "resultados" / "compuertas.json"
APROBADA, FALLA, NO_EVALUADA, NO_APLICA = "aprobada", "rechazada", "no_evaluada", "no_aplica"


def ahora() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ---------------------------------------------------------------- G3
def compuerta_g3(cliente, mv, params) -> dict:
    run = cliente.get_run(mv.run_id)
    recall = run.data.metrics["recall_phishing"]
    piso = params["compuertas"]["recall_phishing_min"]
    return {"decision": APROBADA if recall >= piso else FALLA,
            "valor": round(recall, 6), "umbral": piso,
            "motivo": f"recall de phishing {recall:.4f} {'>=' if recall >= piso else '<'} {piso}"}


# ---------------------------------------------------------------- G4
def compuerta_g4(modelo, params) -> dict:
    ruta = RAIZ / params["datos"]["fuera_distribucion"]
    tope = params["compuertas"]["legitimas_bloqueadas_max"]
    if not ruta.exists():
        return {"decision": NO_EVALUADA, "valor": None, "umbral": tope,
                "motivo": f"no existe {ruta.relative_to(RAIZ)}; el equipo debe construir el conjunto"}
    # El conjunto solo necesita la URL y su etiqueta: el extractor del modelo calcula el resto.
    df = pd.read_csv(ruta)
    col_url = cargar_contrato()["entrada"]["url"]
    if col_url not in df.columns:
        return {"decision": FALLA, "valor": None, "umbral": tope,
                "motivo": f"el conjunto fuera de distribución no tiene la columna {col_url}"}
    col_y = cargar_contrato()["etiqueta"]["columna"]
    if col_y in df.columns:          # se usan solo las filas legítimas (label 1)
        df = df[df[col_y] == 1]
    if df.empty:
        return {"decision": NO_EVALUADA, "valor": None, "umbral": tope,
                "motivo": "el conjunto fuera de distribución no tiene filas legítimas"}
    pos = cargar_contrato()["etiqueta"]["clase_positiva"]
    pred = modelo.predict(df[[col_url]])
    bloqueada = pd.Series(pred == pos, index=df.index)   # legítimas que el modelo marca como phishing
    tasa = float(bloqueada.mean())
    resultado = {"decision": APROBADA if tasa <= tope else FALLA, "valor": round(tasa, 6), "umbral": tope,
                 "n_legitimas": int(len(df)),
                 "motivo": f"{int(bloqueada.sum())} de {len(df)} URL legítimas bloqueadas ({tasa:.2%})"}
    if "fuente" in df.columns:       # qué sitios bloquea el modelo, para el análisis del informe
        resultado["por_fuente"] = {f: round(float(v), 4) for f, v in bloqueada.groupby(df["fuente"]).mean().items()}
    return resultado


# ---------------------------------------------------------------- G5
def compuerta_g5(cliente, nombre, mv, modelo, params) -> dict:
    vigente = version_con_alias(cliente, nombre, ALIAS_PREPRODUCCION)
    if vigente is None or vigente.version == mv.version:
        return {"decision": NO_APLICA, "valor": None, "umbral": None,
                "motivo": "no hay versión vigente con la que comparar"}
    # Ambas versiones se miden en la misma partición de prueba de los datos actuales.
    X, y = leer_datos(params)
    _, X_prueba, _, y_prueba = particionar(X, y, params)
    modelo_vigente = mlflow.sklearn.load_model(f"models:/{nombre}/{vigente.version}")
    r_cand = metricas_phishing(y_prueba, modelo.predict(X_prueba))["recall_phishing"]
    r_vig = metricas_phishing(y_prueba, modelo_vigente.predict(X_prueba))["recall_phishing"]
    tol = params["compuertas"]["tolerancia_vs_vigente"]
    ok = r_cand >= r_vig - tol
    return {"decision": APROBADA if ok else FALLA, "valor": round(r_cand, 6), "umbral": round(r_vig - tol, 6),
            "motivo": f"candidata v{mv.version} {r_cand:.4f} frente a vigente v{vigente.version} {r_vig:.4f}"}


# ---------------------------------------------------------------- comandos
def obtener_version(cliente, nombre, version):
    """Versión del registro, o un error legible si ese número no existe."""
    try:
        return cliente.get_model_version(nombre, str(version))
    except Exception:
        salir_con_error(f"No existe la versión {version} de '{nombre}'. "
                        "Revisen los números con: python src/compuertas.py estado")


def evaluar(args, params, cliente, nombre):
    version = args.version
    if version is None:
        mv = version_con_alias(cliente, nombre, ALIAS_CANDIDATA)
        if mv is None:
            salir_con_error("No hay versión con alias 'candidata'. Ejecuta antes src/entrenar.py.")
    else:
        mv = obtener_version(cliente, nombre, version)
    modelo = mlflow.sklearn.load_model(f"models:/{nombre}/{mv.version}")

    g3 = compuerta_g3(cliente, mv, params)
    g4 = compuerta_g4(modelo, params)
    g5 = compuerta_g5(cliente, nombre, mv, modelo, params)
    bloquea_g4 = g4["decision"] == FALLA or (g4["decision"] == NO_EVALUADA and params["compuertas"]["exigir_g4"])
    rechazos = []
    if g3["decision"] == FALLA:
        rechazos.append(f"G3: {g3['motivo']}")
    if bloquea_g4:
        rechazos.append(f"G4: {g4['motivo']}")
    if g5["decision"] == FALLA:
        rechazos.append(f"G5: {g5['motivo']}")
    decision = "rechazada" if rechazos else "pendiente_G6"

    # Todo queda en el registro de modelos, también el rechazo y su motivo.
    for g, r in (("g3", g3), ("g4", g4), ("g5", g5)):
        cliente.set_model_version_tag(nombre, mv.version, f"{g}_decision", r["decision"])
        cliente.set_model_version_tag(nombre, mv.version, f"{g}_motivo", r["motivo"])
    cliente.set_model_version_tag(nombre, mv.version, "compuertas_automaticas", decision)
    cliente.set_model_version_tag(nombre, mv.version, "compuertas_fecha_utc", ahora())
    if rechazos:
        cliente.set_model_version_tag(nombre, mv.version, "estado", "rechazada")
        cliente.set_model_version_tag(nombre, mv.version, "motivo_rechazo", " | ".join(rechazos))
    elif mv.tags.get("estado") == "rechazada":
        # Una versión rechazada que se vuelve a evaluar y pasa regresa a candidata.
        cliente.set_model_version_tag(nombre, mv.version, "estado", "candidata")
        cliente.delete_model_version_tag(nombre, mv.version, "motivo_rechazo")
    completo, faltan = linaje_completo(cliente, nombre, mv.version)
    cliente.set_model_version_tag(nombre, mv.version, "linaje_completo", str(completo).lower())

    resultado = {"version": mv.version, "G3": g3, "G4": g4, "G5": g5, "decision": decision,
                 "motivos_rechazo": rechazos, "linaje_completo": completo, "linaje_faltante": faltan}
    escribir_json(SALIDA, resultado)
    for g in ("G3", "G4", "G5"):
        print(f"  [{resultado[g]['decision']:>11}] {g}: {resultado[g]['motivo']}")
    print(f"[compuertas] Versión {mv.version}: {decision}. Linaje completo: {completo}"
          + (f" (falta: {', '.join(faltan)})" if faltan else ""))
    if decision == "pendiente_G6":
        print(f"  Siguiente paso (G6, otra persona): python src/compuertas.py aprobar "
              f"--version {mv.version} --aprobador \"Nombre Apellido\"")


def motivo_no_aprobable(entrenador: str, origen: str, aprobador: str, exigir_ci: bool) -> str | None:
    """Motivo por el que G6 no admite la aprobación, o None si la admite.

    Con exigir_ci, solo se aprueban versiones entrenadas en el CI. Así quien entrena y quien
    aprueba quedan identificados con el mismo tipo de nombre (el usuario de GitHub), y una
    versión entrenada en una laptop no llega a producción.
    """
    if not aprobador.strip():
        return "G6 exige el nombre de quien aprueba."
    if aprobador.strip().lower() == entrenador.strip().lower():
        return f"G6 exige una persona distinta de quien entrenó ({entrenador})."
    if exigir_ci and origen != "ci":
        return ("Solo se aprueban versiones entrenadas en el CI, que es el entorno de referencia "
                f"(esta versión tiene origen '{origen or 'desconocido'}').")
    return None


def aprobar(args, params, cliente, nombre):
    mv = obtener_version(cliente, nombre, args.version)
    if mv.tags.get("compuertas_automaticas") != "pendiente_G6":
        salir_con_error(f"La versión {mv.version} no pasó G3 a G5 "
                        f"(estado: {mv.tags.get('compuertas_automaticas', 'sin evaluar')}).")
    if mv.tags.get("estado") == "rechazada":
        # Un rechazo registrado no se borra con una aprobación: primero se vuelve a evaluar.
        salir_con_error(f"La versión {mv.version} está rechazada ({mv.tags.get('motivo_rechazo', 'sin motivo')}). "
                        f"Para reconsiderarla, evalúenla de nuevo con: "
                        f"python src/compuertas.py evaluar --version {mv.version}")
    tags_run = cliente.get_run(mv.run_id).data.tags
    motivo = motivo_no_aprobable(tags_run.get("entrenado_por", ""), tags_run.get("origen", ""),
                                 args.aprobador, args.exigir_ci)
    if motivo:
        salir_con_error(motivo)
    anterior = version_con_alias(cliente, nombre, ALIAS_PREPRODUCCION)
    cliente.set_model_version_tag(nombre, mv.version, "g6_decision", APROBADA)
    cliente.set_model_version_tag(nombre, mv.version, "g6_aprobado_por", args.aprobador)
    cliente.set_model_version_tag(nombre, mv.version, "g6_fecha_utc", ahora())
    if args.evidencia:
        cliente.set_model_version_tag(nombre, mv.version, "g6_evidencia", args.evidencia)
    produccion = version_con_alias(cliente, nombre, ALIAS_PRODUCCION)
    for v, e in estados_al_aprobar(mv.version, getattr(anterior, "version", None),
                                   getattr(produccion, "version", None)).items():
        cliente.set_model_version_tag(nombre, v, "estado", e)
    # Mover el alias es la promoción. Para revertir, se aprueba de nuevo una versión anterior.
    cliente.set_registered_model_alias(nombre, ALIAS_PREPRODUCCION, mv.version)
    print(f"[G6] Versión {mv.version} aprobada por {args.aprobador} y promovida a '{ALIAS_PREPRODUCCION}'"
          + (f" (antes: v{anterior.version})." if anterior else "."))


def rechazar(args, params, cliente, nombre):
    mv = obtener_version(cliente, nombre, args.version)
    vigente = version_con_alias(cliente, nombre, ALIAS_PREPRODUCCION)
    if vigente is not None and vigente.version == mv.version:
        # Si se rechazara la versión que sirve la API, el servicio seguiría usándola.
        salir_con_error(f"La versión {mv.version} es la que lleva el alias '{ALIAS_PREPRODUCCION}'. "
                        "Primero aprueben otra versión (reversión) y luego rechacen esta.")
    for k, v in (("g6_decision", FALLA), ("g6_aprobado_por", args.aprobador), ("g6_fecha_utc", ahora()),
                 ("estado", "rechazada"), ("motivo_rechazo", f"G6: {args.motivo}")):
        cliente.set_model_version_tag(nombre, mv.version, k, v)
    if args.evidencia:
        cliente.set_model_version_tag(nombre, mv.version, "g6_evidencia", args.evidencia)
    print(f"[G6] Versión {mv.version} rechazada por {args.aprobador}: {args.motivo}")


def estado(args, params, cliente, nombre):
    alias = {}
    for a in (ALIAS_CANDIDATA, ALIAS_PREPRODUCCION, ALIAS_PRODUCCION):
        v = version_con_alias(cliente, nombre, a)
        if v is not None:
            alias.setdefault(v.version, []).append(a)
    filas = []
    for mv in sorted(cliente.search_model_versions(f"name='{nombre}'"), key=lambda m: int(m.version)):
        t = mv.tags
        filas.append({"version": mv.version, "alias": ",".join(alias.get(mv.version, [])),
                      "estado": t.get("estado", ""), "G3": t.get("g3_decision", ""),
                      "G4": t.get("g4_decision", ""), "G5": t.get("g5_decision", ""),
                      "G6": t.get("g6_decision", ""), "aprobado_por": t.get("g6_aprobado_por", ""),
                      "linaje": t.get("linaje_completo", "")})
    print(pd.DataFrame(filas).to_string(index=False) if filas else "No hay versiones registradas.")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="comando")
    p = sub.add_parser("evaluar"); p.add_argument("--version")
    p = sub.add_parser("aprobar"); p.add_argument("--version", required=True)
    p.add_argument("--aprobador", required=True)
    p.add_argument("--exigir-ci", action="store_true",
                   help="solo aprueba versiones entrenadas en el CI (lo usa el workflow de aprobación)")
    p.add_argument("--evidencia", default="", help="enlace a la ejecución que registra la decisión")
    p = sub.add_parser("rechazar"); p.add_argument("--version", required=True)
    p.add_argument("--aprobador", required=True); p.add_argument("--motivo", required=True)
    p.add_argument("--evidencia", default="", help="enlace a la ejecución que registra la decisión")
    sub.add_parser("estado")
    args = ap.parse_args()
    args.comando = args.comando or "evaluar"
    if args.comando == "evaluar" and not hasattr(args, "version"):
        args.version = None

    params = cargar_params()
    cliente = configurar_mlflow(params)
    nombre = params["modelo"]["nombre_registro"]
    {"evaluar": evaluar, "aprobar": aprobar, "rechazar": rechazar, "estado": estado}[args.comando](
        args, params, cliente, nombre)


if __name__ == "__main__":
    main()
