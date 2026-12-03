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

Cuando se configura PostgreSQL, el servicio conserva conteos horarios por intervalo de
las características supervisadas y expone el índice de estabilidad poblacional en /deriva.
Cada referencia viaja con el modelo. Se excluyen las solicitudes de la sonda (X-Sonda)
y los conteos se guardan sin URL ni observaciones individuales.

Monitoreo operativo: un middleware mide cada solicitud (ruta, código y duración), la
escribe en el registro del servicio sin la URL y la suma a las métricas que expone
/metricas (src/metricas_servicio.py): volumen, errores del servidor y del cliente, y
latencia p50, p95 y p99 por ruta desde el arranque.

Protección de /predecir (informe, secciones 4.4 y 4.8): valida el formato de la URL (422), limita las
solicitudes por cliente en una ventana de 60 s (429 con Retry-After; el tope sale de la variable
LIMITE_SOLICITUDES_POR_MINUTO) y responde 500 con un mensaje fijo si la inferencia falla, sin
registrar la URL. Cada clasificación de /predecir lleva un aviso: es una evaluación automatizada.

Uso (desde la raíz del repositorio, con el entorno activado):
  uvicorn servicio:app --app-dir src --port 8000
  MODELO_LOCAL=modelo uvicorn servicio:app --app-dir src --port 8000
  Documentación interactiva: http://127.0.0.1:8000/docs
"""
import ipaddress
import json
import logging
import math
import os
import re
import threading
import time
from collections import deque
from contextlib import ExitStack, asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

import pandas as pd
from comun import (ALIAS_PREPRODUCCION, RAIZ, cargar_contrato, cargar_params, configurar_mlflow,
                   prob_phishing, version_con_alias)
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from psycopg import Error as ErrorPostgres
from pydantic import BaseModel, ConfigDict, Field, field_validator
from starlette.routing import Match

import mlflow.sklearn  # después de comun, que configura variables de entorno de MLflow
from deriva_trafico import AlmacenDeriva
from metricas_servicio import MetricasServicio

UMBRAL_POR_DEFECTO = 0.5  # solo si el modelo registrado no trae su propio umbral de decisión
LARGO_MAXIMO_URL = 2048
AVISO = ("Esta clasificación es una evaluación automatizada a partir de las características léxicas de la URL "
         "y no garantiza que el enlace sea seguro o malicioso.")
ERROR_INFERENCIA = "Error interno al clasificar la URL."
LIMITE_POR_DEFECTO = 120      # solicitudes por minuto y por cliente a /predecir
VENTANA_LIMITE_S = 60.0
MAX_CLAVES_LIMITE = 10_000    # clientes distintos que el limitador recuerda a la vez
estado = {"modelo": None, "version": None, "huella_datos": None, "error": None, "origen": None, "linaje": {}}
# Hijo del registro de uvicorn: dentro del contenedor sale por la misma salida que el resto
# de sus mensajes, que Render guarda en los registros del servicio.
registro = logging.getLogger("uvicorn.servicio")


def referencia_historica_v4(meta: dict) -> dict | None:
    """Recupera la referencia reconstruida para la imagen de staging de la versión 4."""
    if os.environ.get("DERIVA_ENTORNO") != "staging" or str(meta.get("version")) != "4":
        return None
    ruta = Path(__file__).parent / "referencias_deriva" / "v4.json"
    try:
        historico = json.loads(ruta.read_text(encoding="utf-8"))
        campos = {"commit": "commit_entrenamiento", "huella_datos_sha256": "huella_datos_sha256",
                  "run_id": "run_id"}
        if str(meta["version"]) == historico["version_modelo"] and all(
            meta.get(campo) == historico[origen] for campo, origen in campos.items()
        ):
            return historico["referencia_deriva"]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        registro.warning("Referencia reconstruida de la versión 4 no disponible (%s)", type(exc).__name__)
    return None


def cargar_desde_carpeta(carpeta: Path) -> None:
    """Modelo empaquetado en la imagen: lo carga de la carpeta y lee su linaje de version.json."""
    if not (carpeta / "MLmodel").exists():
        estado["error"] = f"No hay un modelo exportado en {carpeta}."
        return
    meta = json.loads((carpeta / "version.json").read_text(encoding="utf-8")) if (carpeta / "version.json").exists() else {}
    modelo = mlflow.sklearn.load_model(str(carpeta))
    if not getattr(modelo, "referencia_deriva", None):
        referencia = referencia_historica_v4(meta)
        if referencia is not None:
            modelo.referencia_deriva = referencia
    estado["modelo"] = modelo
    estado["version"] = meta.get("version")
    estado["huella_datos"] = meta.get("huella_datos_sha256")
    estado["origen"] = "imagen"
    estado["linaje"] = {k: meta.get(k) for k in ("alias", "commit", "compuertas_automaticas", "g6_decision",
                                                 "g6_aprobado_por", "exportado_utc")}


@asynccontextmanager
async def ciclo_de_vida(app: FastAPI):
    """Al arrancar, carga el modelo una sola vez: de la imagen o del registro."""
    app.state.metricas = MetricasServicio()   # las métricas cuentan desde este arranque
    app.state.limite = LimiteTasa(limite_por_minuto())
    if os.environ.get("MODELO_LOCAL"):
        carpeta = Path(os.environ["MODELO_LOCAL"])
        cargar_desde_carpeta(carpeta if carpeta.is_absolute() else RAIZ / carpeta)
    else:
        params = cargar_params()
        cliente = configurar_mlflow(params)
        nombre = params["modelo"]["nombre_registro"]
        mv = version_con_alias(cliente, nombre, ALIAS_PREPRODUCCION)
        if mv is None:
            estado["error"] = (f"No hay versión con alias '{ALIAS_PREPRODUCCION}'. "
                               "Apruébenla con el workflow Aprobación G6.")
        else:
            estado["modelo"] = mlflow.sklearn.load_model(f"models:/{nombre}/{mv.version}")
            estado["version"] = mv.version
            estado["huella_datos"] = mv.tags.get("huella_datos_sha256")
            estado["origen"] = "registro"
    dsn = os.environ.get("DERIVA_DATABASE_URL")
    app.state.deriva = None
    app.state.deriva_configurada = bool(dsn)
    with ExitStack() as recursos:
        if dsn:
            try:
                app.state.deriva = recursos.enter_context(AlmacenDeriva(dsn, os.environ.get("DERIVA_ENTORNO", "")))
            except (ErrorPostgres, ValueError) as exc:
                registro.warning("Configuración de deriva no disponible (%s)", type(exc).__name__)
        yield


class LimiteTasa:
    """Límite de solicitudes por clave en una ventana deslizante, en memoria y sin dependencias.

    Guarda las marcas de tiempo de cada clave en un deque y descarta las que salen de la ventana.
    Las claves vacías se podan cuando la tabla llega a su tope; si sigue llena de claves activas, la
    clave nueva pasa sin registrarse, para no bloquear a clientes legítimos ni crecer sin límite.
    """

    def __init__(self, maximo: int, ventana_s: float = VENTANA_LIMITE_S, max_claves: int = MAX_CLAVES_LIMITE,
                 reloj=time.monotonic):
        self._maximo = maximo
        self._ventana = ventana_s
        self._max_claves = max_claves
        self._reloj = reloj
        self._marcas: dict[str, deque] = {}
        self._ultima_poda = float("-inf")
        self._candado = threading.Lock()

    def _vencer(self, marcas: deque, ahora: float) -> None:
        while marcas and marcas[0] <= ahora - self._ventana:
            marcas.popleft()

    def _podar(self, ahora: float) -> None:
        for clave in list(self._marcas):
            self._vencer(self._marcas[clave], ahora)
            if not self._marcas[clave]:
                del self._marcas[clave]

    def permitir(self, clave: str) -> tuple[bool, int]:
        """(True, 0) si la solicitud cabe en el límite; si no, (False, segundos hasta que cabe)."""
        with self._candado:
            ahora = self._reloj()
            marcas = self._marcas.get(clave)
            if marcas is None:
                if len(self._marcas) >= self._max_claves and ahora - self._ultima_poda >= 1.0:
                    self._ultima_poda = ahora
                    self._podar(ahora)
                if len(self._marcas) >= self._max_claves:
                    return True, 0
                marcas = self._marcas[clave] = deque()
            self._vencer(marcas, ahora)
            if len(marcas) >= self._maximo:
                return False, max(1, math.ceil(marcas[0] + self._ventana - ahora))
            marcas.append(ahora)
            return True, 0


def limite_por_minuto() -> int:
    """Tope de solicitudes por minuto: LIMITE_SOLICITUDES_POR_MINUTO, o 120 si falta o no es válida."""
    texto = os.environ.get("LIMITE_SOLICITUDES_POR_MINUTO", "")
    try:
        valor = int(texto)
    except ValueError:
        valor = 0
    if valor < 1:
        if texto:
            registro.warning(json.dumps({"aviso": "LIMITE_SOLICITUDES_POR_MINUTO no es válida", "uso": LIMITE_POR_DEFECTO}))
        return LIMITE_POR_DEFECTO
    return valor


app = FastAPI(
    title="Clasificador de URL de phishing", lifespan=ciclo_de_vida,
    description="Clasifica una URL como phishing o legítima a partir de sus características léxicas, sin visitarla. "
                + AVISO)
app.state.metricas = MetricasServicio()
app.state.limite = LimiteTasa(limite_por_minuto())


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
    if ruta in {"/metricas", "/deriva"}:   # consultar el monitoreo no altera las métricas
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


_ETIQUETA_HOST = re.compile(r"[A-Za-z0-9_-]+")
_SOLO_NUMEROS_Y_PUNTOS = re.compile(r"[0-9.]+")


def formato_url_valido(u: str) -> bool:
    """True si u es una URL http o https con host: una IPv4 o un nombre con al menos un punto.

    Solo revisa la forma del texto, no si el sitio existe. Rechaza los caracteres de control ASCII
    (también los que urlsplit descartaría en silencio, como el salto de línea) y los espacios en el
    host; en la ruta y la consulta los espacios se aceptan.
    """
    if not isinstance(u, str) or any(ord(c) < 32 or ord(c) == 127 for c in u):
        return False
    try:
        partes = urlsplit(u)
        partes.port                       # lanza ValueError si el puerto no es un número válido
    except ValueError:
        return False
    host = partes.hostname
    if partes.scheme not in ("http", "https") or not host or " " in partes.netloc:
        return False
    if _SOLO_NUMEROS_Y_PUNTOS.fullmatch(host):
        try:
            ipaddress.IPv4Address(host)
            return True
        except ValueError:
            return False
    etiquetas = host.split(".")
    return len(etiquetas) >= 2 and all(_ETIQUETA_HOST.fullmatch(e) for e in etiquetas)


class EntradaURL(BaseModel):
    """La URL que se quiere clasificar. El servicio no la visita."""
    model_config = ConfigDict(json_schema_extra={"example": {"url": "https://www.handisport.org"}})
    url: str = Field(min_length=1, max_length=LARGO_MAXIMO_URL)

    @field_validator("url")
    @classmethod
    def _formato(cls, v: str) -> str:
        if not formato_url_valido(v.strip()):
            raise ValueError("La URL debe empezar por http:// o https:// y tener un host válido.")
        return v     # sin normalizar: la ruta aplica el strip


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


def limitar_solicitudes(request: Request) -> None:
    """Responde 429 con Retry-After si el cliente supera su tope por minuto.

    El cliente es la cabecera CF-Connecting-IP, que Cloudflare agrega al tráfico de Render, o la
    dirección de la conexión si falta. Cuenta también las solicitudes con X-Sonda. Se resuelve
    antes de validar el cuerpo, así que las entradas inválidas también gastan del límite.
    """
    clave = (request.headers.get("cf-connecting-ip") or (request.client.host if request.client else "") or "?")[:64]
    permitido, espera_s = request.app.state.limite.permitir(clave)
    if not permitido:
        raise HTTPException(status_code=429, detail="Demasiadas solicitudes. Intente de nuevo más tarde.",
                            headers={"Retry-After": str(espera_s)})


@app.post("/predecir", dependencies=[Depends(limitar_solicitudes)])
def predecir(entrada: EntradaURL, request: Request):
    try:
        if estado["modelo"] is None:
            raise HTTPException(status_code=503, detail=estado["error"])
        url = entrada.url.strip()
        if not url:
            raise HTTPException(status_code=422, detail="La URL está vacía.")
        fila = pd.DataFrame({cargar_contrato()["entrada"]["url"]: [url]})
        p = float(prob_phishing(estado["modelo"], fila)[0])
        caracteristicas = estado["modelo"].named_steps["extractor"].transform(fila).iloc[0].to_dict()
        referencia = getattr(estado["modelo"], "referencia_deriva", None)
        almacen = request.app.state.deriva
        if almacen and referencia and estado["version"] is not None and not request.headers.get("x-sonda"):
            try:
                almacen.registrar(estado["version"], referencia, caracteristicas)
            except ErrorPostgres as exc:
                registro.warning("No se pudo guardar un conteo de deriva (%s)", type(exc).__name__)
        umbral = float(getattr(estado["modelo"], "umbral", UMBRAL_POR_DEFECTO))  # elegido en validación
        return {"probabilidad_phishing": round(p, 6), "umbral": umbral,
                "clase": "phishing" if p >= umbral else "legitima", "version_modelo": estado["version"],
                "caracteristicas": {k: round(v, 6) for k, v in caracteristicas.items()}, "aviso": AVISO}
    except HTTPException:
        raise
    except Exception as e:
        # Solo el tipo de la excepción y la ruta: su mensaje o la URL podrían llevar datos personales.
        registro.error(json.dumps({"ruta": "/predecir", "error": type(e).__name__}))
        return JSONResponse(status_code=500, content={"detail": ERROR_INFERENCIA})


@app.get("/deriva")
def informe_deriva(request: Request) -> dict:
    """Resumen de los últimos 24 bloques horarios del modelo activo."""
    almacen = request.app.state.deriva
    version = estado["version"]
    referencia = getattr(estado["modelo"], "referencia_deriva", None)
    if almacen is None:
        situacion = "indisponible" if request.app.state.deriva_configurada else "desactivada"
    elif version is None or not referencia:
        situacion = "sin_referencia"
    else:
        try:
            return almacen.informe(version, referencia)
        except ErrorPostgres as exc:
            registro.warning("No se pudieron leer los conteos de deriva (%s)", type(exc).__name__)
            situacion = "indisponible"
    return {"estado": situacion, "version_modelo": version, "muestras": None, "resultados": []}
