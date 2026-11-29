"""Prueba rápida del servicio: envía filas reales de la partición de prueba a /predecir.

Toma N URL de phishing y N legítimas de la partición de prueba (nunca vistas en el
entrenamiento), envía cada URL al servicio, que calcula sus 20 características con el
extractor del modelo, y compara la respuesta con la etiqueta real.

Uso (con el servicio levantado en otra terminal):
  python src/probar_api.py [--n 3] [--url http://127.0.0.1:8000]
"""
import argparse

import httpx

from comun import cargar_contrato, cargar_params, leer_datos, particionar


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=3, help="filas por clase")
    ap.add_argument("--url", default="http://127.0.0.1:8000")
    args = ap.parse_args()

    try:
        salud = httpx.get(f"{args.url}/salud", timeout=10).json()
    except httpx.HTTPError:
        raise SystemExit(f"No responde ningún servicio en {args.url}. Levántenlo antes en otra terminal con: "
                         "uvicorn servicio:app --app-dir src --port 8000")
    print("GET /salud ->", salud)
    if salud.get("estado") != "ok":
        raise SystemExit("El servicio no tiene modelo cargado; revisa el paso de aprobación G6.")

    params = cargar_params()
    nombres = cargar_contrato()["etiqueta"]["nombres"]
    X, y = leer_datos(params)
    _, X_prueba, _, y_prueba = particionar(X, y, params)
    col_url = cargar_contrato()["entrada"]["url"]
    aciertos = 0
    for clase in (0, 1):
        for idx in y_prueba[y_prueba == clase].index[: args.n]:
            cuerpo = {"url": str(X_prueba.loc[idx, col_url])}
            r = httpx.post(f"{args.url}/predecir", json=cuerpo, timeout=10).json()
            ok = r["clase"] == nombres[clase]
            aciertos += ok
            print(f"fila {idx:>6}  real={nombres[clase]:<9} predicha={r['clase']:<9} "
                  f"p_phishing={r['probabilidad_phishing']:.4f}  {'OK' if ok else 'ERROR'}")
    print(f"Aciertos: {aciertos} de {2 * args.n}")


if __name__ == "__main__":
    main()
