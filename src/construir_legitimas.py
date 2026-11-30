"""Arma la versión 2 del dataset: URL legítimas con ruta de sitios que PhiUSIIL ya considera legítimos.

Toma una muestra de dominios legítimos de la partición de entrenamiento, descarta los de la
partición de prueba y los de los sitios de G4, lee el sitemap que cada sitio declara en su
robots.txt (o /sitemap.xml) y extrae URL del propio sitio que tienen ruta. Escribe
data/raw/legitimas_con_ruta.csv con las columnas URL, TLD, label (1), fuente y
fecha_extraccion, que luego se versiona con DVC y el entrenamiento agrega solo a la
partición de entrenamiento.

Seguridad. Robots.txt y sitemaps son contenido externo: no se usa un analizador XML, cada
descarga tiene un tope de tamaño (también al descomprimir) y de tiempo, y el script no
visita las URL que extrae.

Uso:  python src/construir_legitimas.py
"""
from __future__ import annotations

import asyncio
import random
import re
import sys
import zlib
from datetime import datetime, timezone

import pandas as pd
import yaml

from comun import RAIZ, cargar_contrato, cargar_params, leer_datos, particionar, ruta_csv
from construir_ood import CABECERAS, del_dominio_con_ruta, es_indice, extraer_locs, muestra
from extractor import partes_url

CONFIG = RAIZ / "fuentes_legitimas.yaml"
FUENTES_OOD = RAIZ / "fuentes_ood.yaml"
_SITEMAP_EN_ROBOTS = re.compile(r"^\s*sitemap:\s*(\S+)", re.IGNORECASE | re.MULTILINE)


def sin_www(host: str) -> str:
    return host[4:] if host.startswith("www.") else host


def pertenece(host: str, dominios: set[str]) -> bool:
    """El host es uno de los dominios o un subdominio de alguno."""
    return any(host == d or host.endswith("." + d) for d in dominios)


def dominios_candidatos(X_ent, y_ent, X_prueba, dominios_ood: set[str], n: int, semilla: int) -> list[str]:
    """Hosts legítimos de entrenamiento que no aparecen en prueba ni en los sitios de G4."""
    col_url = cargar_contrato()["entrada"]["url"]
    hosts = lambda urls: {partes_url(u)["host"] for u in urls}  # noqa: E731
    en_prueba = {sin_www(h) for h in hosts(X_prueba[col_url])}
    legitimos = sorted(h for h in hosts(X_ent.loc[y_ent == 1, col_url])
                       if h and sin_www(h) not in en_prueba and not pertenece(sin_www(h), dominios_ood))
    return sorted(random.Random(semilla).sample(legitimos, min(n, len(legitimos))))


async def descargar(cliente, url: str, max_bytes: int) -> str:
    async with cliente.stream("GET", url) as r:
        r.raise_for_status()
        datos = bytearray()
        async for bloque in r.aiter_bytes():
            datos.extend(bloque)
            if len(datos) > max_bytes:
                raise ValueError("descarga demasiado grande")
    datos = bytes(datos)
    if datos[:2] == b"\x1f\x8b":
        d = zlib.decompressobj(16 + zlib.MAX_WBITS)
        datos = d.decompress(datos, max_bytes)
        if d.unconsumed_tail:
            raise ValueError("descomprimido demasiado grande")
    return datos.decode("utf-8", errors="replace")


async def urls_de_un_sitio(cliente, host: str, cfg: dict, semilla: int) -> list[str]:
    """URL con ruta del sitio, según su sitemap. Devuelve [] si el sitio no publica uno legible."""
    max_bytes = cfg["megabytes_maximos_por_archivo"] * 2**20
    try:
        robots = await descargar(cliente, f"https://{host}/robots.txt", max_bytes)
        sitemaps = _SITEMAP_EN_ROBOTS.findall(robots)[:2]
    except Exception:
        sitemaps = []
    sitemaps = sitemaps or [f"https://{host}/sitemap.xml"]
    urls = []
    for sm in sitemaps:
        try:
            xml = await descargar(cliente, sm, max_bytes)
            if es_indice(xml):
                for hijo in muestra(extraer_locs(xml), cfg["hijos_maximos_por_indice"], semilla):
                    try:
                        urls += extraer_locs(await descargar(cliente, hijo, max_bytes))
                    except Exception:
                        pass
            else:
                urls += extraer_locs(xml)
        except Exception:
            continue
        if urls:
            break
    dominio = sin_www(host)
    return muestra([u for u in urls if del_dominio_con_ruta(u, dominio)], cfg["urls_por_sitio"], semilla)


async def recolectar(hosts: list[str], cfg: dict) -> dict[str, list[str]]:
    import httpx

    limite = asyncio.Semaphore(cfg["peticiones_simultaneas"])
    resultados: dict[str, list[str]] = {}
    hechos = 0

    async def uno(i, host):
        nonlocal hechos
        async with limite:
            try:
                resultados[host] = await asyncio.wait_for(
                    urls_de_un_sitio(cliente, host, cfg, cfg["semilla"] + i), timeout=4 * cfg["segundos_por_peticion"])
            except Exception:
                resultados[host] = []
            hechos += 1
            if hechos % 100 == 0:
                con_urls = sum(1 for v in resultados.values() if v)
                print(f"  {hechos} de {len(hosts)} sitios revisados, {con_urls} con URL útiles", flush=True)

    async with httpx.AsyncClient(headers=CABECERAS, timeout=cfg["segundos_por_peticion"],
                                 follow_redirects=True) as cliente:
        await asyncio.gather(*(uno(i, h) for i, h in enumerate(hosts)))
    return resultados


def main():
    cfg = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))
    params = cargar_params()
    col_url = cargar_contrato()["entrada"]["url"]
    dominios_ood = {s["dominio"] for s in yaml.safe_load(FUENTES_OOD.read_text(encoding="utf-8"))["sitios"]}

    X, y = leer_datos(params)
    X_ent, X_prueba, y_ent, _ = particionar(X, y, params)
    hosts = dominios_candidatos(X_ent, y_ent, X_prueba, dominios_ood, cfg["dominios_a_probar"], cfg["semilla"])
    print(f"Revisando el sitemap de {len(hosts)} dominios legítimos de entrenamiento ...", flush=True)
    resultados = asyncio.run(recolectar(hosts, cfg))

    ya_vistas = set(pd.read_csv(ruta_csv(params), usecols=[col_url], encoding="utf-8-sig")[col_url]
                    .astype(str).str.strip().str.lower())
    ood = RAIZ / params["datos"]["fuera_distribucion"]
    if ood.exists():
        ya_vistas |= set(pd.read_csv(ood)[col_url].astype(str).str.strip().str.lower())
    fecha = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    filas = [{col_url: u, "TLD": partes_url(u)["tld"], "label": 1, "fuente": host, "fecha_extraccion": fecha}
             for host in sorted(resultados) for u in resultados[host]
             if u.strip().lower() not in ya_vistas]
    if not filas:
        sys.exit("No se obtuvo ninguna URL; revisen la conexión y fuentes_legitimas.yaml.")
    salida = RAIZ / params["datos"]["legitimas_con_ruta"]
    salida.parent.mkdir(parents=True, exist_ok=True)
    df = pd.DataFrame(filas).drop_duplicates(col_url)
    df.to_csv(salida, index=False)
    print(f"\n{len(df)} URL legítimas con ruta de {df['fuente'].nunique()} sitios en {salida.relative_to(RAIZ)}")


if __name__ == "__main__":
    main()
