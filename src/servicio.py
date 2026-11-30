"""Servicio de inferencia con FastAPI.

Carga del registro de modelos la versión con alias "preproduccion" (la que pasó G3 a G5
y fue aprobada en G6) y responde con la probabilidad de phishing de una URL. El modelo
registrado es un Pipeline cuyo primer paso es el extractor compartido (src/extractor.py),
así que el servicio calcula las 20 características con el mismo código que el
entrenamiento. No descarga ni visita la URL: solo analiza el texto.

Dos formas de cargar el modelo:
- En la imagen Docker, la variable MODELO_LOCAL apunta a la carpeta que exportó
  src/exportar_modelo.py. El servicio no se conecta al registro y lee de version.json
  qué versión lleva (versión, umbral, huella de datos, commit y compuertas).
- En desarrollo, sin MODELO_LOCAL, busca en el registro la versión con alias "preproduccion".

Cada petición agrega sus 20 características a resultados/lote_servicio.csv para el
monitoreo de deriva. La URL no se guarda, porque puede llevar parámetros con datos
personales (recomendación de seguridad del informe). Las peticiones de la sonda de
monitoreo (cabecera X-Sonda, src/monitorear.py) no entran a ese lote, para que el tráfico
sintético no se confunda con las URL reales.

Monitoreo operativo: un middleware mide cada solicitud (ruta, código y duración), la
escribe en el registro del servicio sin la URL y la suma a las métricas que expone
/metricas (src/metricas_servicio.py): volumen, errores del servidor y del cliente, y
latencia p50, p95 y p99 por ruta desde el arranque.

Uso (desde la raíz del repositorio, con el entorno activado):
  uvicorn servicio:app --app-dir src --port 8000
  MODELO_LOCAL=modelo uvicorn servicio:app --app-dir src --port 8000
  Documentación interactiva: http://127.0.0.1:8000/docs
"""
import csv
import json
import logging
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path
from datetime import datetime, timezone

import pandas as pd
from comun import (ALIAS_PREPRODUCCION, RAIZ, cargar_contrato, cargar_params, configurar_mlflow,
                   prob_phishing, version_con_alias)
from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from starlette.routing import Match

import mlflow.sklearn  # después de comun, que configura variables de entorno de MLflow
from extractor import CARACTERISTICAS
from metricas_servicio import MetricasServicio

LOTE = RAIZ / "resultados" / "lote_servicio.csv"
UMBRAL_POR_DEFECTO = 0.5  # solo si el modelo registrado no trae su propio umbral de decisión
LARGO_MAXIMO_URL = 2048
estado = {"modelo": None, "version": None, "huella_datos": None, "error": None, "origen": None, "linaje": {}}
# Hijo del registro de uvicorn: dentro del contenedor sale por la misma salida que el resto
# de sus mensajes, que Render guarda en los registros del servicio.
registro = logging.getLogger("uvicorn.servicio")


def cargar_desde_carpeta(carpeta: Path) -> None:
    """Modelo empaquetado en la imagen: lo carga de la carpeta y lee su linaje de version.json."""
    if not (carpeta / "MLmodel").exists():
        estado["error"] = f"No hay un modelo exportado en {carpeta}."
        return
    meta = json.loads((carpeta / "version.json").read_text(encoding="utf-8")) if (carpeta / "version.json").exists() else {}
    estado["modelo"] = mlflow.sklearn.load_model(str(carpeta))
    estado["version"] = meta.get("version")
    estado["huella_datos"] = meta.get("huella_datos_sha256")
    estado["origen"] = "imagen"
    estado["linaje"] = {k: meta.get(k) for k in ("alias", "commit", "compuertas_automaticas", "g6_decision",
                                                 "g6_aprobado_por", "exportado_utc")}


@asynccontextmanager
async def ciclo_de_vida(app: FastAPI):
    """Al arrancar, carga el modelo una sola vez: de la imagen o del registro."""
    app.state.metricas = MetricasServicio()   # las métricas cuentan desde este arranque
    if os.environ.get("MODELO_LOCAL"):
        carpeta = Path(os.environ["MODELO_LOCAL"])
        cargar_desde_carpeta(carpeta if carpeta.is_absolute() else RAIZ / carpeta)
        yield
        return
    params = cargar_params()
    cliente = configurar_mlflow(params)
    nombre = params["modelo"]["nombre_registro"]
    mv = version_con_alias(cliente, nombre, ALIAS_PREPRODUCCION)
    if mv is None:
        estado["error"] = (f"No hay versión con alias '{ALIAS_PREPRODUCCION}'. "
                           "Apruébenla con el workflow Aprobación G6.")
    else:
        estado["modelo"] = mlflow.sklearn.load_model(f"models:/{nombre}@{ALIAS_PREPRODUCCION}")
        estado["version"] = mv.version
        estado["huella_datos"] = mv.tags.get("huella_datos_sha256")
        estado["origen"] = "registro"
    yield


app = FastAPI(title="Clasificador de URL de phishing", lifespan=ciclo_de_vida)
app.state.metricas = MetricasServicio()


def ruta_de(request: Request) -> str:
    """Plantilla de la ruta que atiende la solicitud, u "otra" si ninguna coincide.

    Se usa la plantilla y no el texto pedido, para que una ruta inventada (por ejemplo, la
    de un escaneo automático) no deje datos en las métricas ni las haga crecer sin límite.
    """
    for ruta in request.app.router.routes:
        coincide, _ = ruta.matches(request.scope)
        if coincide != Match.NONE:
            return ruta.path
    return "otra"


@app.middleware("http")
async def medir(request: Request, call_next):
    """Mide cada solicitud y la registra sin la URL ni el cuerpo."""
    ruta = ruta_de(request)
    if ruta == "/metricas":          # consultar las métricas no las altera
        return await call_next(request)
    inicio = time.perf_counter()
    codigo = 500                     # si la ruta lanza una excepción no controlada, responde 500
    try:
        respuesta = await call_next(request)
        codigo = respuesta.status_code
        return respuesta
    finally:
        ms = (time.perf_counter() - inicio) * 1000
        request.app.state.metricas.registrar(ruta, codigo, ms)
        registro.info(json.dumps({"ruta": ruta, "metodo": request.method, "estado": codigo, "ms": round(ms, 1)}))


class EntradaURL(BaseModel):
    """La URL que se quiere clasificar. El servicio no la visita."""
    model_config = ConfigDict(json_schema_extra={"example": {"url": "https://www.handisport.org"}})
    url: str = Field(min_length=1, max_length=LARGO_MAXIMO_URL)


@app.get("/salud")
def salud():
    """Estado del servicio y versión del modelo que está sirviendo."""
    if estado["modelo"] is None:
        return {"estado": "sin_modelo", "detalle": estado["error"]}
    return {"estado": "ok", "version_modelo": estado["version"], "origen_modelo": estado["origen"],
            "umbral": float(getattr(estado["modelo"], "umbral", UMBRAL_POR_DEFECTO)),
            "huella_datos_sha256": estado["huella_datos"], **estado["linaje"]}


@app.get("/metricas")
def metricas(request: Request):
    """Volumen, errores y latencia por ruta desde el arranque del servicio."""
    return {"version_modelo": estado["version"], "exportado_utc": estado["linaje"].get("exportado_utc"),
            **request.app.state.metricas.resumen()}


@app.post("/predecir")
def predecir(entrada: EntradaURL, request: Request):
    if estado["modelo"] is None:
        raise HTTPException(status_code=503, detail=estado["error"])
    url = entrada.url.strip()
    if not url:
        raise HTTPException(status_code=422, detail="La URL está vacía.")
    fila = pd.DataFrame({cargar_contrato()["entrada"]["url"]: [url]})
    p = float(prob_phishing(estado["modelo"], fila)[0])
    caracteristicas = estado["modelo"].named_steps["extractor"].transform(fila).iloc[0].to_dict()
    if not request.headers.get("x-sonda"):
        registrar_en_lote(caracteristicas)
    umbral = float(getattr(estado["modelo"], "umbral", UMBRAL_POR_DEFECTO))  # elegido en validación
    return {"probabilidad_phishing": round(p, 6), "umbral": umbral,
            "clase": "phishing" if p >= umbral else "legitima", "version_modelo": estado["version"],
            "caracteristicas": {k: round(v, 6) for k, v in caracteristicas.items()}}


def registrar_en_lote(caracteristicas: dict) -> None:
    """Agrega las características de la petición (no la URL) al lote del monitoreo de deriva."""
    LOTE.parent.mkdir(parents=True, exist_ok=True)
    nuevo = not LOTE.exists()
    with open(LOTE, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["fecha_utc"] + CARACTERISTICAS)
        if nuevo:
            w.writeheader()
        w.writerow({"fecha_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), **caracteristicas})
