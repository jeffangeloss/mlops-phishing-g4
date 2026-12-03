"""Cifras reales del escenario automatizado para la comparación del Capítulo 4.

Reúne lo que registran GitHub Actions y el registro de modelos, sin transcribir nada a mano:

- De GitHub Actions (API, con la CLI gh): duración, resultado y disparo (automático o a
  pedido) de cada ejecución de CI, CT, CD, Imagen Docker, Aprobación G6 y Monitoreo. Del
  registro de cada CD toma además el entorno, la versión desplegada y cuánto tarda Render
  desde el deploy hook hasta servir la imagen nueva, y marca como reversión el despliegue
  de una versión menor que la anterior del mismo entorno. Solo cuentan en las medianas los
  despliegues verificados por la marca exportado_utc; un CD sin esa verificación queda
  listado pero fuera de las cifras. De cada aprobación G6 toma la decisión o el motivo
  del rechazo.
- Del registro de modelos de MLflow (DagsHub): las versiones, su linaje completo
  (comun.linaje_completo), sus compuertas, su entorno y la huella de sus predicciones, que
  delata las corridas que se reproducen hasta 12 decimales.

Escribe resultados/metricas_pipeline.json y docs/escenario_automatizado.md, que la línea
base (docs/linea_base.md) usa como columna «después». El informe toma de ahí sus cifras.

Uso (con la CLI gh autenticada y las variables de MLflow del .env cargadas):
  python src/metricas_pipeline.py
"""
from __future__ import annotations

import json
import re
import statistics
import subprocess
from datetime import datetime, timezone
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
WORKFLOWS = {"ci.yml": "CI", "ct.yml": "CT", "cd.yml": "CD", "docker.yml": "Imagen Docker",
             "aprobacion.yml": "Aprobación G6", "monitoreo.yml": "Monitoreo"}
MARCA = r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?)Z"


# ---------------------------------------------------------------- funciones puras
def resumen_minutos(segundos: list[float]) -> dict:
    if not segundos:
        return {"n": 0, "mediana_min": None, "min_min": None, "max_min": None}
    return {"n": len(segundos), "mediana_min": round(statistics.median(segundos) / 60, 2),
            "min_min": round(min(segundos) / 60, 2), "max_min": round(max(segundos) / 60, 2)}


def coma(x) -> str:
    """Número con coma decimal, como lo escribe el informe."""
    return "sin dato" if x is None else str(x).replace(".", ",")


def motivo_g6(log: str) -> str | None:
    """Decisión registrada por compuertas.py en una ejecución de Aprobación G6, o el motivo del rechazo."""
    for linea in log.splitlines():
        if m := re.match(r"^\S+\s+\[(?:ERROR|G6)\] (.+)$", linea):
            return m.group(1).strip()
    return None


def disparo(evento: str) -> str:
    """Una ejecución a pedido la lanza una persona; las demás las lanza un push, un PR o el reloj."""
    return "a pedido" if evento == "workflow_dispatch" else "automático"


def _instante(linea: str) -> datetime:
    return datetime.fromisoformat(re.match(MARCA, linea).group(1)[:26]).replace(tzinfo=timezone.utc)


def analizar_despliegue(log: str) -> dict | None:
    """Entorno, imagen, versión y segundos de Render de un CD que desplegó; None si no desplegó."""
    lineas = log.splitlines()
    hook = next((l for l in lineas if "[desplegar] Render aceptó" in l), None)
    linea = next((l for l in lineas if "[desplegar] En línea:" in l), None)
    entorno = next((m.group(1) for l in lineas if (m := re.search(r"^\S+\s+ENTORNO: (\w+)", l))), None)
    if not hook or not linea:
        return None
    return {"entorno": entorno, "imagen": re.search(r"despliegue de (\S+) \(HTTP", hook).group(1),
            "version": int(re.search(r"sirve la versión (\d+)", linea).group(1)),
            "segundos_render": round((_instante(linea) - _instante(hook)).total_seconds(), 1),
            # El CD exige la misma exportación (exportado_utc) y la imprime.
            "verificado": any(re.search(r"/salud: .*exportado \d{4}-", l) for l in lineas)}


def marcar_despliegues(despliegues: list[dict]) -> list[dict]:
    """Ordena por fecha y marca cada despliegue según la versión anterior de su entorno."""
    ultima: dict[str, int] = {}
    marcados = []
    for d in sorted(despliegues, key=lambda d: d["inicio"]):
        previa = ultima.get(d["entorno"])
        tipo = ("primer despliegue" if previa is None else "redespliegue" if d["version"] == previa
                else "reversión" if d["version"] < previa else "promoción")
        marcados.append({**d, "tipo": tipo, "version_previa": previa})
        ultima[d["entorno"]] = d["version"]
    return marcados


def texto_detenidas(rechazadas: list[str], total: int) -> str:
    """Cuántas versiones detienen G3 a G5 y cuáles son, sin confundir el número de versión con un total."""
    if not rechazadas:
        return "ninguna"
    nombres = ", ".join(rechazadas[:-1]) + " y " + rechazadas[-1] if len(rechazadas) > 1 else rechazadas[0]
    return f"{len(rechazadas)} de {total} ({'versión' if len(rechazadas) == 1 else 'versiones'} {nombres})"


def grupos_reproducidos(versiones: list[dict]) -> list[list[str]]:
    """Versiones que comparten la huella de sus probabilidades de prueba (idénticas hasta 12 decimales)."""
    grupos: dict[str, list[str]] = {}
    for v in versiones:
        if v.get("huella_predicciones"):
            grupos.setdefault(v["huella_predicciones"], []).append(v["version"])
    return [g for g in grupos.values() if len(g) > 1]


# ---------------------------------------------------------------- lectura de los registros
def gh_api(ruta: str, *extra: str) -> str:
    return subprocess.run(["gh", "api", *extra, ruta], check=True, capture_output=True, text=True).stdout


def ejecuciones(repo: str, workflow: str) -> list[dict]:
    # Sin el filtro status=completed de la API, que omite ejecuciones; se filtra aquí.
    salida = gh_api(f"repos/{repo}/actions/workflows/{workflow}/runs?per_page=100", "--paginate",
                    "--jq", '.workflow_runs[] | select(.status == "completed")')
    corridas = []
    for linea in salida.splitlines():
        r = json.loads(linea)
        inicio = datetime.fromisoformat(r["run_started_at"].replace("Z", "+00:00"))
        fin = datetime.fromisoformat(r["updated_at"].replace("Z", "+00:00"))
        corridas.append({"id": r["id"], "evento": r["event"], "disparo": disparo(r["event"]),
                         "rama": r["head_branch"], "resultado": r["conclusion"], "inicio": r["run_started_at"],
                         "segundos": (fin - inicio).total_seconds(), "url": r["html_url"]})
    return corridas


def despliegues(repo: str, corridas_cd: list[dict]) -> list[dict]:
    encontrados = []
    for c in corridas_cd:
        if c["resultado"] != "success":
            continue
        trabajo = json.loads(gh_api(f"repos/{repo}/actions/runs/{c['id']}/jobs"))["jobs"][0]["id"]
        d = analizar_despliegue(gh_api(f"repos/{repo}/actions/jobs/{trabajo}/logs", "--allow-escape-sequences"))
        if d:
            encontrados.append({**d, "inicio": c["inicio"], "minutos_total": round(c["segundos"] / 60, 2),
                                "ejecucion": c["id"], "url": c["url"]})
    return marcar_despliegues(encontrados)


def decisiones_g6(repo: str, corridas: list[dict]) -> list[dict]:
    for c in corridas:
        trabajo = json.loads(gh_api(f"repos/{repo}/actions/runs/{c['id']}/jobs"))["jobs"][0]["id"]
        c["motivo"] = motivo_g6(gh_api(f"repos/{repo}/actions/jobs/{trabajo}/logs", "--allow-escape-sequences"))
    return corridas


def versiones_registro() -> list[dict]:
    from comun import cargar_params, configurar_mlflow, linaje_completo
    params = cargar_params()
    cliente = configurar_mlflow(params)
    nombre = params["modelo"]["nombre_registro"]
    filas = []
    for mv in sorted(cliente.search_model_versions(f"name='{nombre}'"), key=lambda v: int(v.version)):
        run = cliente.get_run(mv.run_id)
        completo, faltan = linaje_completo(cliente, nombre, mv.version)
        p, t, m = run.data.params, run.data.tags, run.data.metrics
        filas.append({"version": mv.version, "origen": t.get("origen", "sin etiqueta"),
                      "commit": t.get("commit", "")[:7], "huella_datos": (mv.tags.get("huella_datos_sha256") or "")[:8],
                      "huella_predicciones": t.get("huella_predicciones"),
                      "python": p.get("entorno_python"), "sistema": p.get("entorno_sistema"),
                      "recall_phishing": m.get("recall_phishing"), "umbral": p.get("umbral_decision"),
                      "compuertas_g3_g5": mv.tags.get("compuertas_automaticas"), "g6": mv.tags.get("g6_decision"),
                      "linaje_completo": completo, "faltan": faltan,
                      "segundos_pipeline": m.get("duracion_corrida_s"),
                      "creada_utc": datetime.fromtimestamp(mv.creation_timestamp / 1000, timezone.utc)
                      .isoformat(timespec="seconds")})
    return filas


# ---------------------------------------------------------------- informe
def documento(repo: str, por_wf: dict, desp: list[dict], versiones: list[dict], generado: str) -> str:
    ct = [c for c in por_wf["ct.yml"] if c["resultado"] == "success"]
    t_pipeline = [v["segundos_pipeline"] for v in versiones if v["segundos_pipeline"] and v["origen"] == "ci"]
    verificados = [d for d in desp if d["verificado"]]
    r_ct, r_desp = resumen_minutos([c["segundos"] for c in ct]), resumen_minutos(
        [d["minutos_total"] * 60 for d in verificados])
    render = [d["segundos_render"] for d in verificados]
    reversiones = [d for d in verificados if d["tipo"] == "reversión"]
    sin_verificar = len(desp) - len(verificados)
    grupos = grupos_reproducidos(versiones)
    completas = sum(v["linaje_completo"] for v in versiones)
    rechazadas = [v["version"] for v in versiones if v["compuertas_g3_g5"] == "rechazada"]

    def lista(xs):
        return ", ".join(xs[:-1]) + " y " + xs[-1] if len(xs) > 1 else "".join(xs)

    lineas = [
        "# Escenario automatizado: cifras de los registros", "",
        f"Generado por `src/metricas_pipeline.py` el {generado} con los registros de GitHub Actions del "
        f"repositorio `{repo}` y con el registro de modelos de DagsHub. No se edita a mano; para actualizarlo, se "
        "vuelve a correr el script. Es la columna «después» de `docs/linea_base.md`.", "",
        "## Resumen por indicador", "",
        "| Indicador | Valor | Fuente |", "|---|---|---|",
        f"| Tiempo de entrenamiento y evaluación | Mediana de {coma(r_ct['mediana_min'])} min ({coma(r_ct['min_min'])} a "
        f"{coma(r_ct['max_min'])}) en {r_ct['n']} ejecuciones exitosas del CT, desde que arranca hasta que la versión "
        f"queda registrada con sus compuertas. Dentro de ese tiempo, el pipeline (datos, entrenamiento, evaluación y "
        f"registro) toma una mediana de {coma(round(statistics.median(t_pipeline), 1) if t_pipeline else None)} s | "
        "Ejecuciones del workflow CT y métrica `duracion_corrida_s` de cada versión |",
        f"| Tiempo de despliegue | Mediana de {coma(r_desp['mediana_min'])} min ({coma(r_desp['min_min'])} a "
        f"{coma(r_desp['max_min'])}) en {r_desp['n']} despliegues verificados, desde el pedido hasta que el servicio "
        f"sirve la imagen nueva. Render tarda una mediana de "
        f"{coma(round(statistics.median(render), 1) if render else None)} s desde el deploy hook"
        + (f". {'Queda fuera 1 despliegue' if sin_verificar == 1 else f'Quedan fuera {sin_verificar} despliegues'} "
           "sin verificación de la imagen" if sin_verificar else "")
        + " | Ejecuciones del workflow CD |",
        "| Tiempo de reversión a la versión anterior | " + (
            "; ".join(f"{coma(d['minutos_total'])} min en {d['entorno']}, de la versión {d['version_previa']} a la {d['version']} "
                      f"(ejecución {d['ejecucion']})"
                      for d in reversiones) or "sin reversiones registradas") + " | Ejecuciones del workflow CD |",
        f"| Versiones con linaje completo (datos, código, parámetros, entorno y ficha) | {completas} de "
        f"{len(versiones)} | Registro de modelos (`comun.linaje_completo`) |",
        f"| Modelo guardado y versionado | {len(versiones)} versiones en el registro, cada una con su modelo, su ficha, "
        "su curva de umbral y su matriz de confusión | Registro de modelos |",
        "| Corridas repetidas con predicciones idénticas | " + (
            "; ".join(f"versiones {lista(g)}" for g in grupos) or "ninguna") +
        ", con las probabilidades de prueba idénticas hasta 12 decimales | Etiqueta `huella_predicciones` |",
        f"| Versiones detenidas por las compuertas G3 a G5 | {texto_detenidas(rechazadas, len(versiones))} | Etiqueta "
        "`compuertas_automaticas` |",
        "| Decisiones de G6 | " + ("; ".join(f"ejecución {c['id']} ({c['inicio'][:10]}): {(c['motivo'] or c['resultado']).rstrip('.')}"
                                            for c in por_wf["aprobacion.yml"]) or "ninguna")
        + " | Ejecuciones del workflow Aprobación G6 |", "",
        "## Ejecuciones de GitHub Actions", "",
        "| Workflow | Ejecuciones | Exitosas | Fallidas | Automáticas | A pedido | Mediana (min) |",
        "|---|---|---|---|---|---|---|"]
    for wf, nombre in WORKFLOWS.items():
        cs = por_wf[wf]
        lineas.append(f"| {nombre} | {len(cs)} | {sum(c['resultado'] == 'success' for c in cs)} | "
                      f"{sum(c['resultado'] == 'failure' for c in cs)} | "
                      f"{sum(c['disparo'] == 'automático' for c in cs)} | {sum(c['disparo'] == 'a pedido' for c in cs)} | "
                      f"{coma(resumen_minutos([c['segundos'] for c in cs])['mediana_min'])} |")
    lineas += ["", "## Despliegues en Render", "",
               "| Inicio (UTC) | Entorno | Versión | Tipo | Imagen | Imagen verificada | Total (min) | Render (s) | Ejecución |",
               "|---|---|---|---|---|---|---|---|---|"]
    lineas += [f"| {d['inicio']} | {d['entorno']} | {d['version']} | {d['tipo']} | `{d['imagen'].split(':')[-1]}` | "
               f"{'sí' if d['verificado'] else 'no'} | {coma(d['minutos_total'])} | "
               f"{coma(d['segundos_render'])} | [{d['ejecucion']}]({d['url']}) |" for d in desp]
    lineas += ["", "## Versiones del registro de modelos", "",
               "| Versión | Origen | Commit | Datos | Sistema | Huella de predicciones | Recall | Umbral | G3 a G5 | G6 | "
               "Linaje | Pipeline (s) |", "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for v in versiones:
        sistema = (v["sistema"] or "").split("-")[0]
        lineas.append(f"| {v['version']} | {v['origen']} | `{v['commit']}` | `{v['huella_datos']}` | {sistema} "
                      f"{v['python'] or ''} | `{(v['huella_predicciones'] or '')[:10]}` | "
                      f"{coma(round(v['recall_phishing'], 4) if v['recall_phishing'] is not None else None)} | "
                      f"{coma(v['umbral']) if v['umbral'] else 'sin ajustar'} | "
                      f"{ {'pendiente_G6': 'pasa', 'rechazada': 'no pasa'}.get(v['compuertas_g3_g5'], v['compuertas_g3_g5'])} | "
                      f"{v['g6'] or 'pendiente'} | {'completo' if v['linaje_completo'] else ', '.join(v['faltan'])} | "
                      f"{coma(round(v['segundos_pipeline'], 1) if v['segundos_pipeline'] else None)} |")
    return "\n".join(lineas) + "\n"


def main():
    repo = subprocess.run(["gh", "repo", "view", "--json", "nameWithOwner", "--jq", ".nameWithOwner"],
                          check=True, capture_output=True, text=True, cwd=RAIZ).stdout.strip()
    por_wf = {wf: ejecuciones(repo, wf) for wf in WORKFLOWS}
    desp = despliegues(repo, por_wf["cd.yml"])
    decisiones_g6(repo, por_wf["aprobacion.yml"])
    versiones = versiones_registro()
    generado = datetime.now(timezone.utc).isoformat(timespec="seconds")
    (RAIZ / "resultados").mkdir(exist_ok=True)
    (RAIZ / "resultados" / "metricas_pipeline.json").write_text(
        json.dumps({"generado_utc": generado, "repo": repo, "ejecuciones": por_wf, "despliegues": desp,
                    "versiones": versiones}, ensure_ascii=False, indent=2), encoding="utf-8")
    texto = documento(repo, por_wf, desp, versiones, generado)
    (RAIZ / "docs" / "escenario_automatizado.md").write_text(texto, encoding="utf-8")
    print(texto)


if __name__ == "__main__":
    main()
