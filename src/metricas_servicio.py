"""Métricas operativas del servicio de inferencia: volumen, errores y latencia por ruta.

El informe pide registrar la latencia, la tasa de errores y el volumen de solicitudes,
además de la deriva de las entradas (src/deriva.py). Este módulo lleva esas cifras en
memoria desde que arranca el servicio, y /metricas las expone para que el workflow de
monitoreo (src/monitorear.py) las compare con sus umbrales.

- Volumen: solicitudes por ruta, desde el arranque.
- Errores: los del servidor (5xx) se separan de los del cliente (4xx), porque una URL
  inválida (422) no es una falla del servicio.
- Latencia: percentiles 50, 95 y 99 de las últimas respuestas exitosas de cada ruta. Las
  respuestas con error quedan fuera, porque un 503 sin modelo responde en un milisegundo y
  haría parecer rápido un servicio caído.

Las cifras se reinician cuando el servicio se reinicia (en el plan gratuito de Render, cada
vez que despierta). No se guarda ninguna URL.
"""
from __future__ import annotations

import math
import threading
import time
from collections import deque
from datetime import datetime, timezone

VENTANA_LATENCIA = 1000   # respuestas exitosas por ruta con las que se calculan los percentiles


def percentil(valores, p: float):
    """Percentil por rango más cercano: el menor valor que deja al menos el p % por debajo."""
    if not valores:
        return None
    ordenados = sorted(valores)
    return ordenados[max(1, math.ceil(p / 100 * len(ordenados))) - 1]


class MetricasServicio:
    def __init__(self, ventana: int = VENTANA_LATENCIA, reloj=time.time):
        self._ventana = ventana
        self._reloj = reloj
        self._inicio = reloj()
        self._rutas: dict[str, dict] = {}
        self._candado = threading.Lock()

    def registrar(self, ruta: str, codigo: int, duracion_ms: float) -> None:
        with self._candado:
            r = self._rutas.setdefault(ruta, {"solicitudes": 0, "exitosas": 0, "errores_cliente": 0,
                                              "errores_servidor": 0, "latencias": deque(maxlen=self._ventana)})
            r["solicitudes"] += 1
            if codigo >= 500:
                r["errores_servidor"] += 1
            elif codigo >= 400:
                r["errores_cliente"] += 1
            else:
                r["exitosas"] += 1
                r["latencias"].append(duracion_ms)

    def resumen(self) -> dict:
        with self._candado:
            rutas = {ruta: {**{k: v for k, v in r.items() if k != "latencias"},
                            "tasa_errores_servidor": r["errores_servidor"] / r["solicitudes"],
                            "latencia_ms": _latencia(list(r["latencias"]))}
                     for ruta, r in self._rutas.items()}
        return {"desde_utc": datetime.fromtimestamp(self._inicio, timezone.utc).isoformat(timespec="seconds"),
                "segundos_activo": round(self._reloj() - self._inicio, 1),
                "solicitudes_total": sum(r["solicitudes"] for r in rutas.values()),
                "rutas": rutas}


def _latencia(muestras: list[float]) -> dict:
    def redondeo(v):
        return None if v is None else round(v, 1)
    return {"muestras": len(muestras), "p50": redondeo(percentil(muestras, 50)),
            "p95": redondeo(percentil(muestras, 95)), "p99": redondeo(percentil(muestras, 99)),
            "max": redondeo(max(muestras, default=None))}
