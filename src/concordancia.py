"""Concordancia del extractor con las características que trae el CSV de PhiUSIIL.

Calcula las 20 características con src/extractor.py desde la columna URL de todas las
filas y mide, para cada una, el porcentaje de filas en que coincide con el valor del CSV,
en total y por clase. Las características reales se comparan con tolerancia de 0,001,
porque el CSV las redondea. Escribe docs/concordancia_extractor.md.

Las tablas de referencia se ajustan aquí con todas las filas, porque el objetivo es medir
si las definiciones coinciden, no evaluar el modelo.

Uso:  python src/concordancia.py
"""
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from comun import RAIZ, cargar_contrato, cargar_params, ruta_csv, sha256_archivo
from extractor import CARACTERISTICAS, ExtractorURL

SALIDA = RAIZ / "docs" / "concordancia_extractor.md"
TOLERANCIA = 1e-3

NOTAS = {
    "URLLength": "En el CSV, las URL legítimas tienen un carácter menos que su longitud real y parte de las de phishing no; el extractor usa la longitud real",
    "NoOfLettersInURL": "El CSV cuenta sobre la URL sin el último carácter en la mayoría de las filas; el extractor cuenta sobre la URL completa sin esquema ni www",
    "LetterRatioInURL": "Hereda las diferencias de NoOfLettersInURL y de URLLength",
    "DegitRatioInURL": "Hereda la diferencia de URLLength",
    "NoOfOtherSpecialCharsInURL": "Igual que las letras, el CSV omite el último carácter en parte de las filas",
    "SpacialCharRatioInURL": "Hereda las diferencias de los especiales y de URLLength",
    "ObfuscationRatio": "Hereda la diferencia de URLLength",
    "URLCharProb": "La tabla original de probabilidades de caracteres no está publicada; el extractor aprende una con las URL de entrenamiento",
}


def main():
    params = cargar_params()
    contrato = cargar_contrato()
    csv = ruta_csv(params)
    col_y = contrato["etiqueta"]["columna"]
    df = pd.read_csv(csv, encoding="utf-8-sig", usecols=["URL", "TLD", *CARACTERISTICAS, col_y])
    print(f"Calculando las 20 características de {len(df)} URL ...")
    extraidas = ExtractorURL().fit(df).transform(df)

    filas = []
    for col in CARACTERISTICAS:
        real = df[col].astype(float)
        nuestro = extraidas[col]
        coincide = (np.abs(nuestro - real) <= TOLERANCIA) if real.round(0).ne(real).any() else (nuestro == real)
        corr = float(np.corrcoef(nuestro, real)[0, 1]) if nuestro.std() > 0 and real.std() > 0 else float("nan")
        filas.append({
            "Característica": col,
            "Total (%)": round(100 * coincide.mean(), 2),
            "Phishing (%)": round(100 * coincide[df[col_y] == 0].mean(), 2),
            "Legítimas (%)": round(100 * coincide[df[col_y] == 1].mean(), 2),
            "Correlación": round(corr, 4),
            "Nota": NOTAS.get(col, ""),
        })
    tabla = pd.DataFrame(filas)
    print(tabla.drop(columns="Nota").to_string(index=False))

    exactas = int((tabla["Total (%)"] >= 99.5).sum())
    encabezado = (
        "# Concordancia del extractor con el CSV de PhiUSIIL\n\n"
        f"Generado por `src/concordancia.py` el {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC sobre "
        f"{len(df)} filas (huella SHA-256 `{sha256_archivo(csv)[:16]}…`). Cada porcentaje indica en cuántas "
        f"filas la característica que calcula `src/extractor.py` desde la URL coincide con la del CSV, "
        f"con tolerancia de {TOLERANCIA} en las características reales.\n\n"
        f"{exactas} de las 20 características coinciden en al menos el 99,5 % de las filas. Las demás "
        "difieren por las razones de la columna Nota, y el modelo se entrena con los valores del extractor, "
        "de modo que el entrenamiento y el servicio calculan cada característica con el mismo código.\n\n"
    )
    columnas = list(tabla.columns)
    md = ["| " + " | ".join(columnas) + " |", "|" + "---|" * len(columnas)]
    md += ["| " + " | ".join(str(v) for v in fila) + " |" for fila in tabla.itertuples(index=False)]
    SALIDA.write_text(encabezado + "\n".join(md) + "\n", encoding="utf-8")
    print(f"\nReporte escrito en {SALIDA.relative_to(RAIZ)}")


if __name__ == "__main__":
    main()
