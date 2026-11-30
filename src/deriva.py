"""Monitoreo de deriva: PSI de URLLength y NoOfSubDomain.

El índice de estabilidad poblacional (population stability index, PSI) compara la
distribución de una característica en un lote nuevo con la de entrenamiento:

    PSI = suma sobre intervalos de (p_lote - p_ent) * ln(p_lote / p_ent)

Los intervalos se fijan con la partición de entrenamiento (deciles) y no cambian
con el lote. Umbrales del informe (Tabla 5): menor que 0,1 estable; entre 0,1 y
0,25 revisión del ingeniero de ML; desde 0,25 alerta a la guardia.

Uso:
  python src/deriva.py --lote prueba                         (partición de prueba; control, PSI cercano a 0)
  python src/deriva.py --lote resultados/lote_servicio.csv   (peticiones recibidas por el servicio)
  python src/deriva.py --lote ruta/a/otro_lote.csv           (CSV con esas columnas o con una columna URL)
"""
import argparse
from pathlib import Path

import numpy as np
import pandas as pd

from comun import (RAIZ, cargar_contrato, cargar_params, datos_entrenamiento, escribir_json,
                   salir_con_error)
from extractor import ExtractorURL

EPS = 1e-6  # evita log(0) cuando un intervalo queda vacío
# Con menos filas, varios intervalos quedan vacíos y el PSI se dispara aunque no haya
# deriva; el nivel se informa, pero marcado como no concluyente.
MIN_FILAS = 100


def bordes_desde_entrenamiento(x_ent: pd.Series, n_intervalos: int) -> np.ndarray:
    """Bordes interiores de los intervalos, calculados solo con entrenamiento.

    Con una característica continua (URLLength) se usan los deciles. Con una de pocos
    valores enteros (NoOfSubDomain, de 0 a 10) varios deciles coinciden; en ese caso
    cada valor observado es su propio intervalo, con el borde a mitad de camino.
    """
    unicos = np.sort(x_ent.unique())
    if len(unicos) <= n_intervalos:
        return (unicos[:-1] + unicos[1:]) / 2
    return np.unique(np.quantile(x_ent, np.linspace(0, 1, n_intervalos + 1)[1:-1]))


def proporciones(x: pd.Series, bordes: np.ndarray) -> np.ndarray:
    # np.searchsorted asigna cada valor a su intervalo; los extremos quedan abiertos,
    # así un valor mayor que todo lo visto en entrenamiento cae en el último intervalo.
    idx = np.searchsorted(bordes, x.to_numpy(), side="right")
    conteo = np.bincount(idx, minlength=len(bordes) + 1)
    return conteo / conteo.sum()


def psi(x_ent: pd.Series, x_lote: pd.Series, n_intervalos: int) -> float:
    bordes = bordes_desde_entrenamiento(x_ent, n_intervalos)
    p_ent = np.clip(proporciones(x_ent, bordes), EPS, None)
    p_lote = np.clip(proporciones(x_lote, bordes), EPS, None)
    return float(np.sum((p_lote - p_ent) * np.log(p_lote / p_ent)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--lote", required=True, help="'prueba' o la ruta a un CSV con las columnas")
    args = ap.parse_args()

    params = cargar_params()
    cfg = params["deriva"]
    X_ent, X_prueba, _, _ = datos_entrenamiento(params)   # mismo entrenamiento que el modelo
    # La referencia son las características que el extractor calcula para la partición de
    # entrenamiento, con sus tablas ajustadas en esa misma partición, igual que el modelo.
    extractor = ExtractorURL(prob_tld_desconocido=params["extractor"]["prob_tld_desconocido"]).fit(X_ent)
    X_ent = extractor.transform(X_ent)
    col_url = cargar_contrato()["entrada"]["url"]
    if args.lote == "prueba":
        lote, nombre_lote = extractor.transform(X_prueba), "partición de prueba"
    else:
        ruta = Path(args.lote).expanduser()
        ruta = ruta if ruta.is_absolute() else RAIZ / ruta
        if not ruta.exists():
            salir_con_error(f"No existe el lote {ruta}. Usen 'prueba', resultados/lote_servicio.csv "
                            "(se crea al probar la API) o la ruta de un CSV propio.")
        lote, nombre_lote = pd.read_csv(ruta), ruta.name
        if col_url in lote.columns:   # un lote de URL se convierte con el mismo extractor
            lote = extractor.transform(lote)
        faltan = [c for c in cfg["caracteristicas"] if c not in lote.columns]
        if faltan:
            salir_con_error(f"El lote {ruta.name} no tiene las columnas {faltan}.")
    concluyente = len(lote) >= MIN_FILAS
    if not concluyente:
        print(f"Aviso: el lote tiene {len(lote)} filas; con menos de {MIN_FILAS} el PSI es poco confiable "
              "y el nivel queda marcado como no concluyente.")

    resultados = []
    for col in cfg["caracteristicas"]:
        valor = psi(X_ent[col], lote[col], cfg["intervalos"])
        if valor >= cfg["psi_alerta"]:
            nivel = "alerta a la guardia"
        elif valor >= cfg["psi_revision"]:
            nivel = "revisión del ingeniero de ML"
        else:
            nivel = "estable"
        if not concluyente:
            nivel += f" (no concluyente, {len(lote)} filas)"
        resultados.append({"caracteristica": col, "psi": round(valor, 6), "nivel": nivel})
        print(f"PSI {col:<14} = {valor:.4f}  -> {nivel}")

    escribir_json(RAIZ / "resultados" / "deriva.json",
                  {"lote": nombre_lote, "filas_lote": int(len(lote)), "concluyente": concluyente, "filas_entrenamiento": int(len(X_ent)),
                   "umbrales": {"revision": cfg["psi_revision"], "alerta": cfg["psi_alerta"]},
                   "resultados": resultados})


if __name__ == "__main__":
    main()
