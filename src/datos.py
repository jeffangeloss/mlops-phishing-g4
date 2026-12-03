"""Etapa 1 del pipeline: compuerta G1 (contrato de datos) y huella del CSV.

Qué hace
  1. Calcula la huella SHA-256 del CSV completo (identifica su contenido exacto).
  2. Verifica el contrato de contrato_datos.yaml: columnas, tipos, nulos, rangos
     y que la etiqueta tenga las dos clases, con phishing (0) como positiva.
  3. En la versión 2 del dataset, verifica además el archivo de URL legítimas con ruta:
     que todas sean legítimas y únicas, que no repitan URL de PhiUSIIL y que no vengan
     de dominios de la partición de prueba ni de los sitios de G4 (sin fuga de datos).
  4. Comprueba que el md5 del CSV de PhiUSIIL y, en la versión 2, el del archivo de legítimas
     coincida con el que registra su archivo .dvc (si alguien copia el CSV a mano y los bytes
     cambian, la compuerta lo rechaza).
  5. Escribe data/huella.json con la huella del dataset y el resultado de cada verificación.

Si una regla falla, termina con código 1 y DVC detiene el pipeline: así no se
entrena con datos que no cumplen el contrato.

Uso:  python src/datos.py
"""
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import yaml

from comun import (RAIZ, cargar_contrato, cargar_params, escribir_json, huella_datos, md5_archivo,
                   md5_registrado_dvc, particionar, ruta_csv, ruta_legitimas, sha256_archivo)
from extractor import partes_url

SALIDA = RAIZ / "data" / "huella.json"
FUENTES_OOD = RAIZ / "fuentes_ood.yaml"


def _sin_www(host: str) -> str:
    return host[4:] if host.startswith("www.") else host


def verificar_huella_dvc(ruta: Path, regla: str) -> dict:
    """Regla {regla, ok, detalle}: el md5 del archivo es el que registra su .dvc."""
    esperado = md5_registrado_dvc(ruta)
    if esperado is None:
        dvc = f"{ruta.name}.dvc"
        detalle = f"{dvc} no trae md5" if ruta.with_name(dvc).exists() else f"no existe {dvc}"
        return {"regla": regla, "ok": False, "detalle": detalle}
    real = md5_archivo(ruta)
    ok = real == esperado
    return {"regla": regla, "ok": ok,
            "detalle": f"md5 {real[:12]}" if ok else f"archivo {real[:12]}, DVC {esperado[:12]}"}


def verificar_legitimas(extra: pd.DataFrame, urls_principal: set[str], hosts_prueba: set[str],
                        dominios_ood: set[str], contrato: dict) -> list[dict]:
    """Reglas del archivo de URL legítimas con ruta (versión 2). Devuelve {regla, ok, detalle}."""
    res = []

    def anotar(regla, ok, detalle=""):
        res.append({"regla": regla, "ok": bool(ok), "detalle": detalle})

    col_url, col_y = contrato["entrada"]["url"], contrato["etiqueta"]["columna"]
    faltan = [c for c in (col_url, contrato["entrada"]["tld"], col_y) if c not in extra.columns]
    anotar("v2: columnas presentes", not faltan, f"faltan: {faltan}" if faltan else f"{len(extra)} filas")
    if faltan:
        return res
    urls = extra[col_url].astype(str).str.strip().str.lower()
    anotar("v2: URL sin vacíos", (urls != "").all() and extra[col_url].notna().all())
    anotar("v2: URL sin duplicados", not urls.duplicated().any(), f"{int(urls.duplicated().sum())} repetidas")
    anotar("v2: todas legítimas (label 1)", (extra[col_y] == 1).all())
    repetidas = int(urls.isin(urls_principal).sum())
    anotar("v2: ninguna URL repetida de PhiUSIIL", repetidas == 0, f"{repetidas} repetidas")
    hosts = urls.map(lambda u: _sin_www(partes_url(u)["host"]))
    en_prueba = int(hosts.isin(hosts_prueba).sum())
    anotar("v2: ningún dominio de la partición de prueba", en_prueba == 0, f"{en_prueba} filas")
    de_g4 = int(hosts.map(lambda h: any(h == d or h.endswith("." + d) for d in dominios_ood)).sum())
    anotar("v2: ningún dominio de los sitios de G4", de_g4 == 0, f"{de_g4} filas")
    return res


def regla_url_repetidas(df: pd.DataFrame, col_url: str) -> dict:
    """Regla informativa (ok siempre): cuántas URL de PhiUSIIL se repiten. No puede rechazar."""
    cuentas = df[col_url].astype(str).str.strip().str.lower().value_counts()
    cuentas = cuentas[cuentas > 1]
    return {"regla": "URL repetidas en PhiUSIIL", "ok": True,
            "detalle": f"{len(cuentas)} URL repetidas en {int(cuentas.sum())} filas; "
                       "el entrenamiento quita las que están en la prueba y deja una copia de las demás"}


def verificar_contrato(df: pd.DataFrame, contrato: dict) -> list[dict]:
    """Devuelve una lista de verificaciones {regla, ok, detalle}."""
    res = []

    def anotar(regla, ok, detalle=""):
        res.append({"regla": regla, "ok": bool(ok), "detalle": detalle})

    col_y = contrato["etiqueta"]["columna"]
    col_url, col_tld = contrato["entrada"]["url"], contrato["entrada"]["tld"]
    esperadas = [col_url, col_tld] + list(contrato["caracteristicas"]) + [col_y]
    faltan = [c for c in esperadas if c not in df.columns]
    anotar("columnas presentes", not faltan, f"faltan: {faltan}" if faltan else f"{len(esperadas)} columnas")
    if faltan:
        return res  # sin columnas no tiene sentido seguir

    # El extractor necesita la URL de cada fila; el TLD arma su tabla de referencia.
    vacias = int(df[col_url].isna().sum() + (df[col_url].astype(str).str.strip() == "").sum())
    anotar("URL sin vacíos", vacias == 0, f"{vacias} filas sin URL" if vacias else f"{len(df)} URL")
    anotar("TLD sin vacíos", df[col_tld].notna().all(), f"{int(df[col_tld].isna().sum())} filas sin TLD")

    for col, regla in contrato["caracteristicas"].items():
        s = df[col]
        if not pd.api.types.is_numeric_dtype(s):
            anotar(f"{col}: tipo numérico", False, f"tipo {s.dtype}")
            continue
        nulos = int(s.isna().sum())
        if nulos:
            anotar(f"{col}: sin nulos", False, f"{nulos} nulos")
        tipo = regla["tipo"]
        if tipo in ("entero", "binario") and not (s.dropna() % 1 == 0).all():
            anotar(f"{col}: valores enteros", False, "hay valores con decimales")
        if tipo == "binario":
            fuera = int((~s.dropna().isin([0, 1])).sum())
            if fuera:
                anotar(f"{col}: solo 0 o 1", False, f"{fuera} filas fuera")
        if "min" in regla and (s < regla["min"]).any():
            anotar(f"{col}: mínimo {regla['min']}", False, f"mínimo observado {s.min()}")
        if "max" in regla and (s > regla["max"]).any():
            anotar(f"{col}: máximo {regla['max']}", False, f"máximo observado {s.max()}")
    errores_caract = [r for r in res if not r["ok"]]
    anotar("20 características: tipo, nulos y rangos", not errores_caract,
           f"{len(errores_caract)} reglas fallidas" if errores_caract else "todas cumplen")

    y = df[col_y]
    valores = set(y.dropna().unique().tolist())
    permitidos = set(contrato["etiqueta"]["valores"])
    anotar("etiqueta con valores permitidos", valores <= permitidos and y.notna().all(),
           f"valores {sorted(valores)}")
    pos = contrato["etiqueta"]["clase_positiva"]
    anotar("clase positiva (phishing) presente", pos in valores,
           f"label {pos} = {contrato['etiqueta']['nombres'][pos]}, {int((y == pos).sum())} filas")
    anotar("ambas clases presentes", len(valores) == 2, str(y.value_counts().to_dict()))
    return res


def main():
    params = cargar_params()
    contrato = cargar_contrato()
    csv = ruta_csv(params)
    if not csv.exists():
        escribir_json(SALIDA, {"estado": "rechazado", "motivo": f"no existe {csv}"})
        raise SystemExit(f"[G1] No se encuentra el CSV en {csv}. Revisa datos.csv en params.yaml.")

    print(f"[G1] Calculando la huella SHA-256 de {csv.name} ...")
    cols = ([contrato["entrada"]["url"], contrato["entrada"]["tld"]] + list(contrato["caracteristicas"])
            + [contrato["etiqueta"]["columna"]])
    cabecera = pd.read_csv(csv, nrows=0).columns
    df = pd.read_csv(csv, usecols=[c for c in cols if c in cabecera])
    verificaciones = verificar_contrato(df, contrato)
    contrato_ok = all(v["ok"] for v in verificaciones)
    if contrato["entrada"]["url"] in df.columns:
        verificaciones.append(regla_url_repetidas(df, contrato["entrada"]["url"]))
    verificaciones.append(verificar_huella_dvc(csv, "huella igual a la registrada en DVC"))
    archivos = {csv.name: sha256_archivo(csv)}
    filas_extra = 0

    extra_ruta = ruta_legitimas(params)
    if extra_ruta is not None:
        if not extra_ruta.exists():
            verificaciones.append({"regla": "v2: archivo de URL legítimas con ruta", "ok": False,
                                   "detalle": f"no existe {extra_ruta.name}; ejecuten dvc pull"})
        elif contrato_ok:
            col_url, col_y = contrato["entrada"]["url"], contrato["etiqueta"]["columna"]
            extra = pd.read_csv(extra_ruta)
            filas_extra = int(len(extra))
            # Mismas filas de prueba que el entrenamiento: la partición solo depende de la etiqueta y la semilla.
            _, X_prueba, _, _ = particionar(df[[col_url]], df[col_y], params)
            hosts_prueba = {_sin_www(partes_url(u)["host"]) for u in X_prueba[col_url]}
            dominios_ood = {s["dominio"] for s in yaml.safe_load(FUENTES_OOD.read_text(encoding="utf-8"))["sitios"]}
            urls_principal = set(df[col_url].astype(str).str.strip().str.lower())
            verificaciones += verificar_legitimas(extra, urls_principal, hosts_prueba, dominios_ood, contrato)
            archivos[extra_ruta.name] = sha256_archivo(extra_ruta)
            verificaciones.append(verificar_huella_dvc(extra_ruta, "v2: huella igual a la registrada en DVC"))
    aprobado = all(v["ok"] for v in verificaciones)
    huella = huella_datos(params) if aprobado else archivos[csv.name]

    escribir_json(SALIDA, {
        "estado": "aprobado" if aprobado else "rechazado",
        "version_dataset": params["datos"].get("version", 1),
        "csv": csv.name,             # solo el nombre: la ruta cambia entre máquinas
        "sha256": huella,            # huella del dataset que se entrena (combinada en la versión 2)
        "archivos": archivos,
        "bytes": csv.stat().st_size,
        "filas": int(len(df)),
        "filas_legitimas_con_ruta": filas_extra,
        "fecha_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "verificaciones": verificaciones,
    })
    for v in verificaciones:
        print(f"  [{'OK ' if v['ok'] else 'FALLA'}] {v['regla']}  {v['detalle']}")
    print(f"[G1] Huella {huella[:16]}...  Resultado: {'APROBADO' if aprobado else 'RECHAZADO'}")
    if not aprobado:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
