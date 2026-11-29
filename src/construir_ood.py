"""Arma el conjunto fuera de distribución de la compuerta G4 a partir de sitemaps públicos.

Para cada sitio de fuentes_ood.yaml descarga su sitemap (y, si es un índice, algunos
sitemaps hijos), extrae las URL, conserva las del propio dominio que tienen ruta, descarta
las que ya están en PhiUSIIL y toma una muestra con semilla fija. Escribe
data/fuera_distribucion.csv con las columnas URL, label (1, legítima), fuente y
fecha_extraccion, que luego se versiona con DVC.

Seguridad. Los sitemaps son contenido externo: el script no usa un analizador XML (solo
busca las etiquetas <loc> con una expresión regular), limita el tamaño de cada descarga,
incluso después de descomprimir, y no visita ninguna de las URL que extrae.

Uso:  python src/construir_ood.py
"""
from __future__ import annotations

import gzip
import html
import random
import re
import sys
import zlib
from datetime import datetime, timezone
from urllib.parse import urlsplit

import pandas as pd
import yaml

from comun import RAIZ, cargar_contrato, cargar_params, ruta_csv

FUENTES = RAIZ / "fuentes_ood.yaml"
CABECERAS = {"User-Agent": "mlops-phishing-ood/1.0 (proyecto academico)"}
_LOC = re.compile(r"<loc>\s*(?:<!\[CDATA\[)?\s*(.*?)\s*(?:\]\]>)?\s*</loc>", re.IGNORECASE | re.DOTALL)
_ES_INDICE = re.compile(r"<sitemapindex", re.IGNORECASE)


# ---------------------------------------------------------------- funciones puras
def extraer_locs(xml: str) -> list[str]:
    """URL dentro de las etiquetas <loc>, sin analizar el XML."""
    return [html.unescape(u).strip() for u in _LOC.findall(xml) if u.strip()]


def es_indice(xml: str) -> bool:
    return bool(_ES_INDICE.search(xml[:2000]))


def del_dominio_con_ruta(url: str, dominio: str) -> bool:
    """La URL es http(s), pertenece al dominio (o a un subdominio) y tiene una ruta real."""
    try:
        partes = urlsplit(url)
    except ValueError:
        return False
    host = (partes.hostname or "").lower()
    if partes.scheme not in ("http", "https"):
        return False
    if host != dominio and not host.endswith("." + dominio):
        return False
    return partes.path.strip("/") != ""


def muestra(urls: list[str], n: int, semilla: int) -> list[str]:
    """Muestra determinista: ordena antes de sortear para no depender del orden del sitemap."""
    unicas = sorted(set(urls))
    if len(unicas) <= n:
        return unicas
    return sorted(random.Random(semilla).sample(unicas, n))


# ---------------------------------------------------------------- descarga
def descargar(cliente, url: str, max_bytes: int) -> str:
    """Descarga un sitemap con tope de tamaño; descomprime .gz también con tope."""
    with cliente.stream("GET", url) as r:
        r.raise_for_status()
        datos = bytearray()
        for bloque in r.iter_bytes():
            datos.extend(bloque)
            if len(datos) > max_bytes:
                raise ValueError(f"{url} supera {max_bytes // 2**20} MB")
    datos = bytes(datos)
    if datos[:2] == b"\x1f\x8b":  # gzip
        d = zlib.decompressobj(16 + zlib.MAX_WBITS)
        datos = d.decompress(datos, max_bytes)
        if d.unconsumed_tail:
            raise ValueError(f"{url} descomprimido supera {max_bytes // 2**20} MB")
    return datos.decode("utf-8", errors="replace")


def urls_del_sitio(cliente, sitio: dict, cfg: dict, semilla: int) -> list[str]:
    max_bytes = cfg["megabytes_maximos_por_archivo"] * 2**20
    xml = descargar(cliente, sitio["sitemap"], max_bytes)
    if es_indice(xml):
        hijos = muestra(extraer_locs(xml), cfg["hijos_maximos_por_indice"], semilla)
        urls = []
        for hijo in hijos:
            try:
                urls += extraer_locs(descargar(cliente, hijo, max_bytes))
            except Exception as e:  # un hijo caído no detiene al resto
                print(f"    aviso: {hijo} no se pudo leer ({e})")
        return urls
    return extraer_locs(xml)


def main():
    import httpx

    cfg = yaml.safe_load(FUENTES.read_text(encoding="utf-8"))
    params = cargar_params()
    col_url = cargar_contrato()["entrada"]["url"]
    en_phiusiil = set(pd.read_csv(ruta_csv(params), usecols=[col_url], encoding="utf-8-sig")[col_url]
                      .astype(str).str.strip().str.lower())
    fecha = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    filas = []
    with httpx.Client(headers=CABECERAS, timeout=30, follow_redirects=True) as cliente:
        for i, sitio in enumerate(cfg["sitios"]):
            semilla = cfg["semilla"] + i
            try:
                candidatas = urls_del_sitio(cliente, sitio, cfg, semilla)
            except Exception as e:
                print(f"[{sitio['nombre']}] no se pudo leer el sitemap: {e}")
                continue
            validas = [u for u in candidatas
                       if del_dominio_con_ruta(u, sitio["dominio"]) and u.strip().lower() not in en_phiusiil]
            elegidas = muestra(validas, cfg["urls_por_sitio"], semilla)
            print(f"[{sitio['nombre']}] {len(candidatas)} URL en el sitemap, {len(validas)} válidas, "
                  f"{len(elegidas)} elegidas")
            filas += [{col_url: u, "label": 1, "fuente": sitio["nombre"], "fecha_extraccion": fecha}
                      for u in elegidas]
    if not filas:
        sys.exit("No se obtuvo ninguna URL; revisen la conexión y fuentes_ood.yaml.")
    salida = RAIZ / params["datos"]["fuera_distribucion"]
    pd.DataFrame(filas).drop_duplicates(col_url).to_csv(salida, index=False)
    print(f"\n{len(filas)} URL legítimas de {len({f['fuente'] for f in filas})} sitios en "
          f"{salida.relative_to(RAIZ)}")


if __name__ == "__main__":
    main()
