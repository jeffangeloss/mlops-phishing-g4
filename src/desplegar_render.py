"""Despliega en Render una imagen ya publicada en GitHub Container Registry y la verifica.

Render ejecuta el servicio a partir de la imagen que construyó y probó el CD. El script llama
al deploy hook del servicio con el parámetro imgURL, que fija la etiqueta exacta de la imagen
(la del modelo que se despliega), y luego consulta /salud hasta que el servicio responde con
esa versión. El plan gratuito se duerme tras 15 minutos sin tráfico y tarda cerca de un minuto
en despertar, así que la espera tolera esos arranques. Después comprueba el servicio desplegado:
una predicción de una URL legítima (con la cabecera X-Sonda, que la excluye de la deriva), /metricas y
/deriva. Si no se puede medir la deriva, falla salvo con --no-exigir-deriva (por ejemplo, al volver
a una versión sin referencia de deriva).

Uso (con RENDER_HOOK y RENDER_URL definidos):
  python src/desplegar_render.py --imagen ghcr.io/usuario/mlops-phishing-api:v8-abc1234 --version 8 \
      --exportado 2026-11-21T23:34:30+00:00 [--no-exigir-deriva]
"""
from __future__ import annotations

import argparse
import http.client
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Callable, NamedTuple

URL_SONDA = "https://www.ulima.edu.pe/"   # legítima y fija: basta una predicción (el límite es de 120 por minuto)
CLAVES_PREDICCION = ("clase", "probabilidad_phishing", "aviso", "version_modelo")
ESTADOS_DERIVA = {"estable", "revision", "alerta", "muestra_insuficiente", "sin_muestras"}  # "alerta": la medición funciona


class Resultado(NamedTuple):
    problemas: list[str]
    avisos: list[str]


def url_del_hook(hook: str, imagen: str) -> str:
    """Agrega imgURL, codificado, a la URL del deploy hook (que ya trae su parámetro key)."""
    separador = "&" if "?" in hook else "?"
    return f"{hook}{separador}imgURL={urllib.parse.quote(imagen, safe='')}"


def disparar(hook: str, imagen: str) -> int:
    """Inicia el despliegue. Render responde 200 (iniciado) o 202 (otro despliegue en curso)."""
    req = urllib.request.Request(url_del_hook(hook, imagen), method="POST")
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.status


def sirve_la_version(salud: dict, version: str, exportado: str | None = None) -> bool:
    """True si /salud muestra la versión pedida y, si se indica, la misma exportación del modelo.

    La versión sola no basta, porque mientras arranca la imagen nueva (o si su despliegue
    falla) Render sigue sirviendo la anterior, que puede llevar la misma versión. La marca
    exportado_utc cambia en cada construcción del CD e identifica la imagen recién publicada.
    """
    if salud.get("estado") != "ok" or str(salud.get("version_modelo")) != str(version):
        return False
    return exportado is None or salud.get("exportado_utc") == exportado


def esperar_version(url_servicio: str, version: str, minutos: int, exportado: str | None = None) -> dict:
    """Consulta /salud hasta que el servicio sirve la imagen desplegada o se agota el tiempo."""
    limite = time.time() + 60 * minutos
    ultimo: dict | str = "sin respuesta"
    while time.time() < limite:
        try:
            with urllib.request.urlopen(f"{url_servicio.rstrip('/')}/salud", timeout=60) as r:
                ultimo = json.load(r)
            print(f"  /salud: versión {ultimo.get('version_modelo')}, estado {ultimo.get('estado')}, "
                  f"exportado {ultimo.get('exportado_utc')}", flush=True)
            if sirve_la_version(ultimo, version, exportado):
                return ultimo
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
            ultimo = str(e)
            print(f"  /salud todavía no responde ({e})", flush=True)
        time.sleep(20)
    raise RuntimeError(f"El servicio no sirvió la imagen nueva (versión {version}, exportada {exportado}) "
                       f"a tiempo; última respuesta: {ultimo}")


def pedir_json(url: str, cuerpo: dict | None = None, timeout: float = 60) -> tuple[int, dict]:
    """(código, JSON) de una consulta al servicio; ante un error HTTP el JSON queda vacío."""
    datos = None if cuerpo is None else json.dumps(cuerpo).encode()
    req = urllib.request.Request(url, data=datos, method="POST" if datos else "GET",
                                 headers={"Content-Type": "application/json", "X-Sonda": "cd"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, {}


def verificar_servicio(url_servicio: str, version: str, exigir_deriva: bool = True,
                       pedir: Callable[..., tuple[int, dict]] = pedir_json) -> Resultado:
    """Comprueba el servicio desplegado: una predicción, /metricas y /deriva.

    Los problemas hacen fallar el despliegue. Los avisos son fallas de /deriva con exigir_deriva en
    False. El estado "alerta" cuenta como correcto: la medición funciona y señala deriva, no una falla.
    """
    base = url_servicio.rstrip("/")
    problemas: list[str] = []
    avisos: list[str] = []

    def consultar(ruta: str, cuerpo: dict | None = None) -> tuple[int | None, dict, str | None]:
        try:
            codigo, datos = pedir(f"{base}{ruta}", cuerpo)
        except (OSError, ValueError, http.client.HTTPException) as e:  # red, tiempo, cuerpo no JSON o cortado
            return None, {}, f"no responde ({type(e).__name__}: {e})"
        return codigo, datos if isinstance(datos, dict) else {}, None

    codigo, cuerpo, error = consultar("/predecir", {"url": URL_SONDA})
    if error or codigo != 200:
        problemas.append(f"/predecir: {error or f'HTTP {codigo}'}; se esperaba 200.")
    else:
        faltan = [k for k in CLAVES_PREDICCION if k not in cuerpo]
        if faltan:
            problemas.append(f"/predecir: falta {', '.join(faltan)} en la respuesta.")
        elif str(cuerpo["version_modelo"]) != str(version):
            problemas.append(f"/predecir: sirve la versión {cuerpo['version_modelo']}; se esperaba {version}.")

    codigo, _, error = consultar("/metricas")
    if error or codigo != 200:
        problemas.append(f"/metricas: {error or f'HTTP {codigo}'}; se esperaba 200.")

    codigo, cuerpo, error = consultar("/deriva")
    estado = cuerpo.get("estado")
    if error or codigo != 200:
        falla = f"/deriva: {error or f'HTTP {codigo}'}; se esperaba 200."
    elif estado not in ESTADOS_DERIVA:
        falla = f"/deriva: estado {estado!r}; no se puede medir la deriva de la versión {version}."
    else:
        falla = None
    if falla:
        (problemas if exigir_deriva else avisos).append(falla)
    return Resultado(problemas, avisos)


def resumir(version: str, url_servicio: str, resultado: Resultado) -> str:
    """Resumen en Markdown de la comprobación posterior al despliegue."""
    lineas = [f"### Comprobación del servicio (versión {version})", "", f"- Servicio: {url_servicio}"]
    lineas += [f"- Problema: {p}" for p in resultado.problemas]
    lineas += [f"- Aviso: {a}" for a in resultado.avisos]
    if not resultado.problemas and not resultado.avisos:
        lineas.append("- /predecir, /metricas y /deriva responden como se espera.")
    return "\n".join(lineas) + "\n"


def main(argv: list[str] | None = None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--imagen", required=True, help="referencia completa de la imagen con su etiqueta")
    ap.add_argument("--version", required=True, help="versión del modelo que debe servir el servicio")
    ap.add_argument("--exportado", required=True,
                    help="exportado_utc del version.json de la imagen, que la distingue de una anterior")
    ap.add_argument("--minutos", type=int, default=15, help="espera máxima del despliegue")
    ap.add_argument("--exigir-deriva", action=argparse.BooleanOptionalAction, default=True,
                    help="falla si /deriva no mide (sin referencia, desactivada, indisponible o ausente)")
    args = ap.parse_args(argv)

    hook, url_servicio = os.environ.get("RENDER_HOOK"), os.environ.get("RENDER_URL")
    if not hook or not url_servicio:
        sys.exit("Faltan RENDER_HOOK o RENDER_URL.")
    estado = disparar(hook, args.imagen)
    print(f"[desplegar] Render aceptó el despliegue de {args.imagen} (HTTP {estado}); esperando ...", flush=True)
    salud = esperar_version(url_servicio, args.version, args.minutos, args.exportado)
    print(f"[desplegar] En línea: {url_servicio} sirve la versión {salud['version_modelo']}")
    salida = os.environ.get("GITHUB_OUTPUT")
    if salida:
        with open(salida, "a", encoding="utf-8") as f:
            f.write(f"url={url_servicio}\nversion={args.version}\n")

    resultado = verificar_servicio(url_servicio, args.version, args.exigir_deriva)
    for aviso in resultado.avisos:
        print(f"::warning::{aviso}")
    for problema in resultado.problemas:
        print(f"::error::{problema}")
    resumen = resumir(args.version, url_servicio, resultado)
    print(resumen, flush=True)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(resumen)
    if resultado.problemas:
        sys.exit(1)


if __name__ == "__main__":
    main()
