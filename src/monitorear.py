"""Monitoreo operativo del servicio desplegado: disponibilidad, latencia, errores y volumen.

Lo corre el workflow monitoreo.yml (todos los días y a pedido) contra el servicio de Render.

1. Espera a que /salud responda con el modelo cargado. El plan gratuito de Render duerme el
   servicio tras 15 minutos sin tráfico, así que esta espera mide también cuánto tarda en
   despertar (disponibilidad).
2. Envía una sonda: N solicitudes a /predecir con URL de prueba fijas, marcadas con la
   cabecera X-Sonda para que el servicio las excluya de los conteos de deriva. La sonda cuenta las
   fallas que el servicio no ve, como un 502 del proxy de Render o un corte de red. Si el
   servicio responde 429 (límite de tasa), espera lo que indica Retry-After y reintenta una
   vez; si el 429 se repite, lo cuenta aparte como "limitada" y lo reporta como problema de
   configuración, no como falla del servicio.
3. Lee /metricas (src/metricas_servicio.py), con el volumen, los errores y la latencia
   medidos dentro del servicio, sin la red. Consulta /deriva para reportar cambios en las entradas;
   en producción, que la deriva no se mida (sin_referencia, desactivada o sin_endpoint) también es problema.
4. Compara las cifras con los umbrales de monitoreo.yaml, escribe el resumen de la ejecución
   y resultados/monitoreo.json, y termina con error si algún indicador supera su umbral. El
   workflow queda entonces en rojo y GitHub lo avisa por correo.

La precisión real del modelo no se mide aquí, porque exige URL con etiqueta verificada
(informe, sección 4.4). La deriva de las entradas la mide src/deriva.py.

Uso:
  URL_STAGING=https://<servicio>.onrender.com python src/monitorear.py [--entorno staging] [--n 30]
  URL_PRODUCCION=https://<servicio>.onrender.com python src/monitorear.py --entorno produccion
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import yaml

RAIZ = Path(__file__).resolve().parents[1]
HOSTS_LOCALES = {"127.0.0.1", "localhost"}
ESPERA_429_MAX_S = 60.0         # tope de la espera de Retry-After antes de reintentar
ESPERA_429_POR_DEFECTO_S = 5.0  # si el 429 no trae un Retry-After en segundos

# URL fijas de la sonda: cinco con forma de sitio legítimo y cinco con rasgos de phishing.
# El servicio no las visita; solo analiza el texto. No se evalúa si las clasifica bien.
URLS_SONDA = [
    "https://www.google.com",
    "https://www.ulima.edu.pe/pregrado/ingenieria-de-sistemas",
    "https://es.wikipedia.org/wiki/Aprendizaje_autom%C3%A1tico",
    "https://github.com/features/actions",
    "https://www.gob.pe/institucion/minsa/noticias",
    "https://paypal-verificacion-cuenta.xyz/login.php?id=123",
    "https://secure-update-banco.com.pe.verify-login.top/acceso",
    "https://192.168.10.5/wp-admin/office365/index.html",
    "https://appleid.apple.com.cuenta-bloqueada.info/recuperar",
    "https://confirmar-pago-netflix.online/actualizar?usuario=1",
]


def url_base(texto: str) -> str:
    """URL base del servicio: https, o http solo en local; sin credenciales, ruta, consulta ni fragmento."""
    partes = urllib.parse.urlsplit(texto.strip())
    try:
        puerto_ok = partes.port is None or partes.port > 0
    except ValueError:  # puerto no numérico o fuera de rango
        puerto_ok = False
    if puerto_ok and (partes.scheme == "https" or (partes.scheme == "http" and partes.hostname in HOSTS_LOCALES)) \
            and partes.hostname and "@" not in partes.netloc \
            and partes.path in ("", "/") and not partes.query and not partes.fragment:
        return f"{partes.scheme}://{partes.netloc}"
    raise SystemExit(f"URL de servicio no válida: {texto!r}")


def cargar_umbrales(ruta: Path = RAIZ / "monitoreo.yaml") -> dict:
    return yaml.safe_load(ruta.read_text(encoding="utf-8"))


ESTADOS_DERIVA_NO_MEDIDA = ("sin_referencia", "desactivada", "sin_endpoint")


def evaluar(metricas: dict, sonda: dict, arranque_s: float | None, umbrales: dict,
            deriva: dict | None = None, entorno: str | None = None) -> list[dict]:
    """Indicadores que superan su umbral. Una lista vacía significa que el servicio está sano.

    En producción, una deriva que el servicio no mide también cuenta como problema."""
    problemas = []

    def problema(indicador, valor, umbral, mensaje=None):
        problemas.append({"indicador": indicador, "valor": valor, "umbral": umbral,
                          **({"mensaje": mensaje} if mensaje else {})})

    if arranque_s is None or arranque_s > umbrales["arranque_max_s"]:
        problema("disponibilidad", arranque_s, umbrales["arranque_max_s"])
    tasa_max = umbrales["tasa_errores_servidor_max"]
    if sonda["enviadas"] and sonda["fallidas"] / sonda["enviadas"] > tasa_max:
        problema("tasa_errores_sonda", round(sonda["fallidas"] / sonda["enviadas"], 4), tasa_max)
    if sonda.get("limitadas"):   # no suman a las fallas: el servicio funciona, pero su límite es bajo para la sonda
        problema("sonda_limitada_429", sonda["limitadas"], 0,
                 "el servicio rechazó solicitudes de la sonda con 429 aun después de reintentar; revise "
                 "LIMITE_SOLICITUDES_POR_MINUTO en el servicio o baje --n")
    situacion_deriva = (deriva or {}).get("estado")
    if situacion_deriva == "alerta":
        maximo_psi = max(r["psi"] for r in deriva["resultados"])
        problema("deriva_entradas", maximo_psi, deriva["umbrales"]["alerta"],
                 f"PSI máximo sobre {deriva['muestras']} solicitudes.")
    elif situacion_deriva == "indisponible":
        problema("monitoreo_deriva", situacion_deriva, "disponible")
    elif entorno == "produccion" and situacion_deriva in ESTADOS_DERIVA_NO_MEDIDA:
        problema("deriva_no_medida", situacion_deriva, "medida",
                 f"Producción no mide la deriva de las entradas (estado {situacion_deriva}).")
    pred = metricas.get("rutas", {}).get("/predecir")
    if not pred or not pred["solicitudes"]:
        problema("solicitudes_predecir", 0, "al menos 1")
        return problemas
    if pred["tasa_errores_servidor"] > tasa_max:
        problema("tasa_errores_servidor", round(pred["tasa_errores_servidor"], 4), tasa_max)
    p95 = pred["latencia_ms"]["p95"]
    if p95 is None or p95 > umbrales["latencia_p95_max_ms"]:
        problema("latencia_p95_ms", p95, umbrales["latencia_p95_max_ms"])
    return problemas


def pedir_json(url: str, cuerpo: dict | None = None, timeout: float = 30) -> tuple[int, dict]:
    """(código, JSON). Ante un error HTTP el JSON queda vacío, salvo en el 429, que trae su Retry-After."""
    datos = None if cuerpo is None else json.dumps(cuerpo).encode()
    req = urllib.request.Request(url, data=datos, method="POST" if datos else "GET",
                                 headers={"Content-Type": "application/json", "X-Sonda": "monitoreo"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, ({"retry_after": e.headers.get("Retry-After")} if e.code == 429 else {})


def esperar_salud(base: str, max_s: float) -> tuple[float | None, dict]:
    """Segundos hasta que /salud responde con el modelo cargado (None si no llega a tiempo)."""
    inicio = time.monotonic()
    salud: dict = {}
    while time.monotonic() - inicio < max_s:
        try:
            codigo, salud = pedir_json(f"{base}/salud", timeout=60)
            if codigo == 200 and salud.get("estado") == "ok":
                return round(time.monotonic() - inicio, 1), salud
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
            salud = {"error": str(e)}
        time.sleep(5)
    return None, salud


def consultar_deriva(base: str) -> dict:
    try:
        codigo, informe = pedir_json(f"{base}/deriva")
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
        return {"estado": "indisponible"}
    if codigo == 404:  # una imagen anterior puede carecer de la ruta
        return {"estado": "sin_endpoint"}
    return informe if codigo == 200 and isinstance(informe, dict) and informe.get("estado") else {
        "estado": "indisponible"}


def espera_429(retry_after) -> float:
    """Segundos que se espera antes de reintentar un 429: Retry-After, con tope de 60 s."""
    try:
        segundos = float(retry_after)
    except (TypeError, ValueError):
        return ESPERA_429_POR_DEFECTO_S
    if math.isnan(segundos):                 # "nan" haría fallar time.sleep
        return ESPERA_429_POR_DEFECTO_S
    return min(max(segundos, 0.0), ESPERA_429_MAX_S)


def sondear(base: str, n: int, dormir=time.sleep) -> dict:
    latencias, fallidas, limitadas = [], 0, 0
    for i in range(n):
        for intento in (1, 2):
            inicio = time.perf_counter()
            try:
                codigo, cuerpo = pedir_json(f"{base}/predecir", {"url": URLS_SONDA[i % len(URLS_SONDA)]})
            except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
                codigo, cuerpo = None, {}
            if codigo == 429 and intento == 1:
                dormir(espera_429(cuerpo.get("retry_after")))
                continue
            break
        if codigo == 200:
            latencias.append((time.perf_counter() - inicio) * 1000)
        elif codigo == 429:
            limitadas += 1
        else:
            fallidas += 1
    latencias.sort()
    return {"enviadas": n, "fallidas": fallidas, "limitadas": limitadas,
            "latencia_cliente_ms": {"p50": round(latencias[len(latencias) // 2], 1) if latencias else None,
                                    "max": round(latencias[-1], 1) if latencias else None}}


def resumen_md(entorno: str, base: str, arranque_s, salud: dict, sonda: dict, metricas: dict,
               umbrales: dict, problemas: list[dict], deriva: dict | None = None) -> str:
    estado = "sin problemas" if not problemas else f"{len(problemas)} indicador(es) fuera de umbral"
    lineas = [f"## Monitoreo de {entorno}: {estado}", "",
              f"- Servicio: {base}, versión del modelo {salud.get('version_modelo', 'desconocida')} "
              f"(exportada {salud.get('exportado_utc', 'sin dato')})",
              f"- Disponibilidad: /salud respondió en {arranque_s if arranque_s is not None else 'más de'} s "
              f"(umbral {umbrales['arranque_max_s']} s)",
              f"- Sonda: {sonda['enviadas']} solicitudes, {sonda['fallidas']} fallidas, "
              f"{sonda.get('limitadas', 0)} limitadas (429); latencia vista "
              f"desde el runner p50 {sonda['latencia_cliente_ms']['p50']} ms, máx. {sonda['latencia_cliente_ms']['max']} ms",
              f"- Métricas del servicio desde {metricas.get('desde_utc', 'sin dato')} "
              f"({metricas.get('segundos_activo', 'sin dato')} s activo), "
              f"{metricas.get('solicitudes_total', 0)} solicitudes en total", "",
              "| Ruta | Solicitudes | Exitosas | 4xx | 5xx | Tasa 5xx | p50 (ms) | p95 (ms) | p99 (ms) | Máx. (ms) |",
              "|---|---|---|---|---|---|---|---|---|---|"]
    for ruta, r in sorted(metricas.get("rutas", {}).items()):
        lat = r["latencia_ms"]
        lineas.append(f"| `{ruta}` | {r['solicitudes']} | {r['exitosas']} | {r['errores_cliente']} | "
                      f"{r['errores_servidor']} | {r['tasa_errores_servidor']:.2%} | {lat['p50']} | {lat['p95']} | "
                      f"{lat['p99']} | {lat['max']} |")
    lineas += ["", f"Umbrales (monitoreo.yaml): p95 de /predecir ≤ {umbrales['latencia_p95_max_ms']} ms y "
                   f"tasa de errores del servidor ≤ {umbrales['tasa_errores_servidor_max']:.0%}."]
    if deriva:
        lineas += ["", f"- Deriva de entradas: {deriva['estado']}. Muestras: {deriva.get('muestras')}. "
                       f"Versión: {deriva.get('version_modelo')}."]
        lineas += [f"  - {r['caracteristica']}: PSI {r['psi']}" for r in deriva.get("resultados", [])]
    if problemas:
        lineas += ["", "Indicadores fuera de umbral:", ""]
        lineas += [f"- {p['indicador']}: {p['valor']} (umbral {p['umbral']})" + (f". {p['mensaje']}" if p.get("mensaje") else "")
                   for p in problemas]
    return "\n".join(lineas) + "\n"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--n", type=int, default=30, help="solicitudes de la sonda a /predecir")
    ap.add_argument("--entorno", choices=["staging", "produccion"], default="staging",
                    help="la URL del servicio sale de URL_STAGING o URL_PRODUCCION")
    args = ap.parse_args()
    variable = "URL_PRODUCCION" if args.entorno == "produccion" else "URL_STAGING"
    base, umbrales = url_base(os.environ.get(variable, "")), cargar_umbrales()

    arranque_s, salud = esperar_salud(base, umbrales["arranque_max_s"])
    sonda = sondear(base, args.n) if arranque_s is not None else {
        "enviadas": 0, "fallidas": 0, "limitadas": 0, "latencia_cliente_ms": {"p50": None, "max": None}}
    metricas = pedir_json(f"{base}/metricas")[1] if arranque_s is not None else {}
    deriva = consultar_deriva(base) if arranque_s is not None else {}
    problemas = evaluar(metricas, sonda, arranque_s, umbrales, deriva, args.entorno)

    texto = resumen_md(args.entorno, base, arranque_s, salud, sonda, metricas, umbrales, problemas, deriva)
    print(texto)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(texto)
    salida = RAIZ / "resultados" / "monitoreo.json"
    salida.parent.mkdir(parents=True, exist_ok=True)
    salida.write_text(json.dumps({"entorno": args.entorno, "url": base, "arranque_s": arranque_s, "salud": salud,
                                  "sonda": sonda, "metricas": metricas, "deriva": deriva, "umbrales": umbrales,
                                  "problemas": problemas}, ensure_ascii=False, indent=2), encoding="utf-8")
    if problemas:
        sys.exit(f"[monitoreo] {len(problemas)} indicador(es) fuera de umbral en {args.entorno}.")


if __name__ == "__main__":
    main()
