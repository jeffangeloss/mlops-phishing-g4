"""Estabilidad de los resultados frente a la semilla del modelo y a la partición de validación.

Qué mide
  Entrena el mismo Pipeline de src/entrenar.py con otras semillas y reporta cómo varían el umbral,
  las métricas de la prueba y la compuerta G4. Las semillas salen de estabilidad.yaml:
    Eje A: cambia la semilla de CatBoost; la partición de validación queda en la de params.yaml.
    Eje B: cambia la semilla de la partición de validación (la que elige el umbral); CatBoost queda
           en la de params.yaml. Como la validación sale del entrenamiento, también cambian las filas
           con que se ajusta el modelo.
  La combinación de params.yaml se entrena una sola vez. La partición de prueba no cambia
  (particion.semilla), porque legitimas_con_ruta.csv excluye los dominios de esa prueba.

Qué NO hace
  No usa MLflow: no registra corridas ni versiones, así que no gasta las corridas del plan
  gratuito de DagsHub ni toca el registro de modelos.

Salida: resultados/estabilidad.json y resultados/estabilidad.md; la tabla también va a la salida
estándar y, en GitHub Actions, al resumen del job.

Uso:  python src/estabilidad.py   (antes, python src/datos.py para la compuerta G1)
"""
import copy
import hashlib
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import yaml
from sklearn.model_selection import train_test_split

from comun import (RAIZ, cargar_contrato, cargar_params, commit_git, datos_entrenamiento, escribir_json,
                   huella_datos, metricas_phishing, prob_phishing, salir_con_error)
from compuertas import compuerta_g4
from entrenar import construir_pipeline
from modelo import ModeloConUmbral, curva_de_umbrales, elegir_umbral_segun

CONFIG = RAIZ / "estabilidad.yaml"
SALIDA_JSON = RAIZ / "resultados" / "estabilidad.json"
SALIDA_MD = RAIZ / "resultados" / "estabilidad.md"
# Métrica de la fila -> clave que devuelve comun.metricas_phishing.
DESDE_METRICAS = {"recall": "recall_phishing", "precision": "precision_phishing", "f1": "f1_phishing",
                  "fn": "fn_phishing_no_detectado", "fp": "fp_legitima_bloqueada"}
RESUMIDAS = ["umbral", "recall", "precision", "f1", "fn", "fp", "g4"]
NOMBRES = {"umbral": "Umbral", "recall": "Recall", "precision": "Precisión", "f1": "F1", "fn": "FN",
           "fp": "FP", "g4": "G4 (legítimas bloqueadas)"}
# Decimales de la media, el mínimo y el máximo, y de la desviación estándar, por métrica.
FORMATO = {"umbral": (2, 3), "recall": (4, 5), "precision": (4, 5), "f1": (4, 5), "fn": (1, 2),
           "fp": (1, 2), "g4": (2, 3)}


# ---------------------------------------------------------------- configuración y combinaciones
def cargar_config(ruta: Path = CONFIG) -> dict:
    return yaml.safe_load(ruta.read_text(encoding="utf-8"))


def combinaciones(semillas_modelo, semillas_validacion, base_modelo: int, base_validacion: int) -> list[dict]:
    """Combinaciones a entrenar: la base una sola vez, luego el eje A y luego el eje B."""
    filas = [{"eje": "base", "semilla_modelo": base_modelo, "semilla_validacion": base_validacion}]
    filas += [{"eje": "A", "semilla_modelo": s, "semilla_validacion": base_validacion}
              for s in semillas_modelo if s != base_modelo]
    filas += [{"eje": "B", "semilla_modelo": base_modelo, "semilla_validacion": s}
              for s in semillas_validacion if s != base_validacion]
    return filas


# ---------------------------------------------------------------- datos de G1
def motivo_g1_invalido(g1: dict | None) -> str | None:
    """Motivo por el que data/huella.json no sirve de aval (mismo criterio que entrenar.py, líneas 122-127)."""
    if g1 is None:
        return "No existe data/huella.json. Ejecuta antes: python src/datos.py"
    if g1.get("estado") != "aprobado":
        return "La compuerta G1 rechazó los datos; revisa data/huella.json."
    return None


def verificar_datos(params: dict) -> dict:
    """Comprueba que el dataset sea el que aprobó G1 y devuelve data/huella.json; si no, termina con error.

    Replica entrenar.py, líneas 122-130.
    """
    ruta = RAIZ / "data" / "huella.json"
    g1 = json.loads(ruta.read_text(encoding="utf-8")) if ruta.exists() else None
    motivo = motivo_g1_invalido(g1)
    if motivo:
        salir_con_error(motivo)
    if huella_datos(params) != g1["sha256"]:
        salir_con_error("Los datos cambiaron desde que G1 los aprobó. Vuelve a ejecutar src/datos.py.")
    return g1


# ---------------------------------------------------------------- un entrenamiento
def separar_validacion(X_ent, y_ent, filas_extra: int, validacion: float, semilla: int):
    """Partición de validación del entrenamiento, estratificada por etiqueta y por origen.

    Replica entrenar.py, líneas 144-148, con la semilla como argumento.
    """
    es_extra = pd.Series(np.arange(len(X_ent)) >= len(X_ent) - filas_extra)
    estratos = y_ent.astype(str).values + es_extra.astype(str).values
    X_fit, X_val, y_fit, y_val, _, extra_val = train_test_split(
        X_ent, y_ent, es_extra, test_size=validacion, stratify=estratos, random_state=semilla)
    return X_fit, X_val, y_fit, y_val, extra_val


def elegir_umbral_en_validacion(pipe, X_val, y_val, extra_val, params: dict) -> dict:
    """Umbral elegido con la validación. Replica entrenar.py, líneas 158-164."""
    cfg_u = params["umbral"]
    pos = cargar_contrato()["etiqueta"]["clase_positiva"]
    candidatos = np.round(np.arange(cfg_u["minimo"], cfg_u["maximo"] + 1e-9, cfg_u["paso"]), 4)
    p_val = ModeloConUmbral.desde_ajustado(pipe, 0.5, pos).prob_positiva(X_val)
    legitimas_val = extra_val.to_numpy() if extra_val.any() else y_val.to_numpy() != pos
    curva = curva_de_umbrales(p_val, y_val.to_numpy() == pos, legitimas_val, candidatos)
    eleccion = elegir_umbral_segun(curva, cfg_u, params["compuertas"]["recall_phishing_min"])
    return {**eleccion, "pos": pos}


def huella_predicciones(probs) -> str:
    """Huella de las probabilidades redondeadas a 12 decimales, igual que entrenar.py, líneas 171-172."""
    return hashlib.sha256(np.round(probs, 12).tobytes()).hexdigest()


def entrenar_combinacion(datos, params: dict, filas_extra: int, comb: dict) -> dict:
    """Entrena con las semillas de la combinación y mide en la prueba fija y en G4."""
    X_ent, X_prueba, y_ent, y_prueba = datos
    p = copy.deepcopy(params)
    p["modelo"]["semilla"] = comb["semilla_modelo"]
    t0 = time.perf_counter()
    X_fit, X_val, y_fit, y_val, extra_val = separar_validacion(
        X_ent, y_ent, filas_extra, p["umbral"]["validacion"], comb["semilla_validacion"])
    pipe = construir_pipeline(p)
    pipe.fit(X_fit, y_fit)
    eleccion = elegir_umbral_en_validacion(pipe, X_val, y_val, extra_val, p)
    modelo = ModeloConUmbral.desde_ajustado(pipe, eleccion["umbral"], eleccion["pos"])
    metricas = metricas_phishing(y_prueba, modelo.predict(X_prueba))
    g4 = compuerta_g4(modelo, p)
    return {**comb, "umbral": eleccion["umbral"],
            **{k: metricas[v] for k, v in DESDE_METRICAS.items()},
            "g4": g4["valor"], "g4_decision": g4["decision"],
            "huella_predicciones": huella_predicciones(prob_phishing(modelo, X_prueba)),
            "segundos": round(time.perf_counter() - t0, 1)}


# ---------------------------------------------------------------- resumen e informe
def resumir(filas: list[dict], metricas: list[str] = RESUMIDAS) -> dict:
    """Media, desviación estándar (ddof=1), mínimo y máximo de cada métrica.

    Ignora los valores None (G4 no evaluada). Con menos de dos valores no hay desviación.
    """
    resumen = {}
    for m in metricas:
        v = np.array([f[m] for f in filas if f.get(m) is not None], dtype=float)
        resumen[m] = None if v.size == 0 else {
            "n": int(v.size), "media": float(v.mean()),
            "desviacion": float(v.std(ddof=1)) if v.size > 1 else None,
            "minimo": float(v.min()), "maximo": float(v.max())}
    return resumen


def comparar_recall(resumen: dict, piso: float) -> dict:
    """Compara el mínimo y la media del recall con compuertas.recall_phishing_min.

    Es solo el criterio de recall de G3; G3 también exige precisión, F1 y tasa de FP (criterios.py).
    """
    r = resumen["recall"]
    return {"piso": piso, "minimo": r["minimo"], "media": r["media"],
            "minimo_cumple": r["minimo"] >= piso, "media_cumple": r["media"] >= piso}


def _num(valor, decimales: int, porcentaje: bool = False) -> str:
    if valor is None:
        return "n/d"
    return f"{valor:.{decimales}%}" if porcentaje else f"{valor:.{decimales}f}"


def tabla_filas_md(filas: list[dict]) -> str:
    """Una fila por entrenamiento, con las semillas y las métricas de la prueba."""
    lineas = ["| Eje | Semilla modelo | Semilla validación | Umbral | Recall | Precisión | F1 | FN | FP "
              "| G4 | Huella de predicciones |",
              "|---|---|---|---|---|---|---|---|---|---|---|"]
    for f in filas:
        lineas.append(f"| {f['eje']} | {f['semilla_modelo']} | {f['semilla_validacion']} | {f['umbral']:.2f} "
                      f"| {f['recall']:.4f} | {f['precision']:.4f} | {f['f1']:.4f} | {f['fn']} | {f['fp']} "
                      f"| {_num(f['g4'], 2, True)} | `{f['huella_predicciones'][:12]}` |")
    return "\n".join(lineas)


def tabla_resumen_md(resumen: dict) -> str:
    """Media, desviación estándar (ddof=1), mínimo y máximo por métrica."""
    lineas = ["| Métrica | n | Media | Desv. est. | Mínimo | Máximo |", "|---|---|---|---|---|---|"]
    for m, r in resumen.items():
        d, d_desv = FORMATO[m]
        pct = m == "g4"
        if r is None:
            lineas.append(f"| {NOMBRES[m]} | 0 | n/d | n/d | n/d | n/d |")
        else:
            lineas.append(f"| {NOMBRES[m]} | {r['n']} | {_num(r['media'], d, pct)} | {_num(r['desviacion'], d_desv, pct)} "
                          f"| {_num(r['minimo'], d, pct)} | {_num(r['maximo'], d, pct)} |")
    return "\n".join(lineas)


def informe_md(filas: list[dict], resumen: dict, comparacion: dict, contexto: dict) -> str:
    """Informe completo en Markdown: entrenamientos, resumen y comparación con G3."""
    verbo = {True: "cumple", False: "no cumple"}
    lineas = ["### Estabilidad de los resultados", "",
              f"- Entrenamientos: {len(filas)} (eje A: semilla de CatBoost; eje B: semilla de la partición de "
              "validación; la base de params.yaml se entrena una vez)",
              f"- Partición de prueba fija: semilla {contexto['semilla_prueba']}",
              f"- Huella de datos: `{contexto['huella_datos'][:12]}`; commit: `{(contexto['commit'] or 'sin_git')[:12]}`",
              "", tabla_filas_md(filas), "", "#### Resumen", "", tabla_resumen_md(resumen), "",
              f"Frente al piso de recall de G3 ({comparacion['piso']}): el mínimo "
              f"{comparacion['minimo']:.4f} {verbo[comparacion['minimo_cumple']]} y la media "
              f"{comparacion['media']:.4f} {verbo[comparacion['media_cumple']]}."]
    if resumen["g4"] is None:
        lineas += ["", "G4 no se evaluó: falta data/fuera_distribucion.csv (se obtiene con `dvc pull`)."]
    return "\n".join(lineas) + "\n"


def main():
    t_inicio = time.perf_counter()
    params, cfg = cargar_params(), cargar_config()
    g1 = verificar_datos(params)
    datos = datos_entrenamiento(params)
    filas_extra = int(g1.get("filas_legitimas_con_ruta", 0))

    plan = combinaciones(cfg["semillas_modelo"], cfg["semillas_validacion"],
                         params["modelo"]["semilla"], params["particion"]["semilla"])
    filas = []
    for i, comb in enumerate(plan, 1):
        fila = entrenar_combinacion(datos, params, filas_extra, comb)
        filas.append(fila)
        print(f"[estabilidad] {i}/{len(plan)} modelo {fila['semilla_modelo']}, validación "
              f"{fila['semilla_validacion']}: recall {fila['recall']:.4f}, umbral {fila['umbral']:.2f}, "
              f"{fila['segundos']} s", flush=True)

    resumen = resumir(filas)
    comparacion = comparar_recall(resumen, params["compuertas"]["recall_phishing_min"])
    contexto = {"semilla_prueba": params["particion"]["semilla"], "huella_datos": g1["sha256"],
                "commit": commit_git()[0]}
    texto = informe_md(filas, resumen, comparacion, contexto)
    escribir_json(SALIDA_JSON, {
        "generado_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), **contexto,
        "semillas_modelo": cfg["semillas_modelo"], "semillas_validacion": cfg["semillas_validacion"],
        "duracion_s": round(time.perf_counter() - t_inicio, 1),
        "entrenamientos": filas, "resumen": resumen, "comparacion_g3": comparacion})
    SALIDA_MD.write_text(texto, encoding="utf-8")
    print(texto)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(texto)


if __name__ == "__main__":
    main()
