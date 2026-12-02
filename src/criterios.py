"""Criterios de aceptación de una versión del modelo: recall, precisión, F1 y matriz de confusión.

Los usan tres puntos, siempre con las métricas que entrenar.py registra en el run de MLflow y
con las metas de params.yaml (bloque compuertas):
  G3 (compuertas.py evaluar)   decide si la versión pasa a la espera de G6.
  G6 (compuertas.py aprobar)   vuelve a evaluar antes de mover el alias, de modo que una versión
                               aprobada con reglas viejas no se promueve sin cumplir las nuevas.
  exportar_modelo.py           con --exigir-aprobacion, el CD de producción se niega si no pasan.

Cuatro criterios, todos en la prueba fija (phishing como clase positiva):
  recall_phishing     >= recall_phishing_min
  precision_phishing  >= precision_phishing_min
  f1_phishing         >= f1_phishing_min
  tasa_fp_prueba      = fp / (fp + vn) de la matriz de confusión <= tasa_fp_prueba_max

Con la prueba fija (los mismos 20 189 phishing y 26 970 legítimas en cada versión), solo los falsos
negativos (FN) y los falsos positivos (FP) mueven las cuatro métricas, y la precisión y la tasa de
FP dependen del mismo FP. Por eso el recall y la precisión deciden casi siempre, y el F1 y la tasa
de FP quedan como comprobaciones explícitas de lo que prometió la Exposición 01 (umbrales de
recall, precisión, F1-score y matriz de confusión).

Es una función pura: solo biblioteca estándar, sin MLflow ni pandas, para que el CD de producción,
que instala solo requirements-servicio.lock, la importe sin arrastrar compuertas.py.
"""
import math

APROBADA, FALLA = "aprobada", "rechazada"   # mismos valores de decisión que compuertas.py
OPUESTO = {">=": "<", "<=": ">"}


def _numero(metricas: dict, clave: str):
    """Valor numérico finito de la métrica, o None si falta o no es un número."""
    v = metricas.get(clave)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        return None
    return float(v)


def _tasa_fp(metricas: dict):
    """fp / (fp + vn) de la matriz de confusión, o None si falta alguna celda o no hay legítimas."""
    fp, vn = _numero(metricas, "fp_legitima_bloqueada"), _numero(metricas, "vn_legitima_aceptada")
    if fp is None or vn is None or fp + vn <= 0:
        return None
    return fp / (fp + vn)


def evaluar_criterios(metricas: dict, cfg: dict) -> dict:
    """Evalúa los cuatro criterios con las métricas de un run y las metas de compuertas.

    metricas: las del run (recall_phishing, precision_phishing, f1_phishing, fp_legitima_bloqueada,
    vn_legitima_aceptada). cfg: el bloque compuertas de params.yaml. Una métrica o una meta ausente
    hace fallar el criterio con un motivo legible, nunca con una excepción.
    Devuelve {"decision", "motivo", "criterios": [{nombre, valor, umbral, ok}]}.
    """
    definiciones = (
        ("recall_phishing", "recall de phishing", _numero(metricas, "recall_phishing"),
         "recall_phishing_min", ">=", "recall_phishing"),
        ("precision_phishing", "precisión de phishing", _numero(metricas, "precision_phishing"),
         "precision_phishing_min", ">=", "precision_phishing"),
        ("f1_phishing", "F1 de phishing", _numero(metricas, "f1_phishing"),
         "f1_phishing_min", ">=", "f1_phishing"),
        ("tasa_fp_prueba", "tasa de falsos positivos", _tasa_fp(metricas),
         "tasa_fp_prueba_max", "<=", "fp_legitima_bloqueada y vn_legitima_aceptada"),
    )
    criterios, lineas = [], []
    for nombre, etiqueta, valor, clave_meta, signo, faltante in definiciones:
        umbral = _numero(cfg, clave_meta)
        if valor is None:
            ok, linea = False, f"{etiqueta}: falta la métrica {faltante} en el run"
        elif umbral is None:
            ok, linea = False, f"{etiqueta}: falta compuertas.{clave_meta} en params.yaml"
        else:
            ok = valor >= umbral if signo == ">=" else valor <= umbral
            linea = f"{etiqueta} {valor:.4f} {signo if ok else OPUESTO[signo]} {umbral}"
        criterios.append({"nombre": nombre, "valor": None if valor is None else round(valor, 6),
                          "umbral": umbral, "ok": ok})
        lineas.append((ok, linea))
    fallan = [linea for ok, linea in lineas if not ok]
    return {"decision": FALLA if fallan else APROBADA,
            "motivo": "; ".join(fallan) if fallan else "; ".join(linea for _, linea in lineas),
            "criterios": criterios}
