"""Pruebas de las métricas operativas del servicio (latencia, errores y volumen)."""
from metricas_servicio import MetricasServicio, percentil


def test_percentil_por_rango_mas_cercano():
    valores = list(range(1, 101))
    assert percentil(valores, 50) == 50
    assert percentil(valores, 95) == 95
    assert percentil(valores, 99) == 99
    assert percentil([30, 10, 20], 50) == 20     # ordena antes de elegir
    assert percentil([7.0], 95) == 7.0
    assert percentil([], 95) is None


def test_los_errores_del_servidor_y_del_cliente_se_cuentan_aparte():
    m = MetricasServicio()
    for _ in range(3):
        m.registrar("/predecir", 200, 10.0)
    m.registrar("/predecir", 503, 1.0)
    m.registrar("/predecir", 422, 1.0)
    r = m.resumen()["rutas"]["/predecir"]
    assert (r["solicitudes"], r["exitosas"], r["errores_cliente"], r["errores_servidor"]) == (5, 3, 1, 1)
    assert r["tasa_errores_servidor"] == 0.2


def test_la_latencia_solo_usa_las_respuestas_exitosas():
    # Un 503 sin modelo responde en 1 ms y haría parecer rápido un servicio caído.
    m = MetricasServicio()
    m.registrar("/predecir", 200, 40.0)
    m.registrar("/predecir", 503, 1.0)
    lat = m.resumen()["rutas"]["/predecir"]["latencia_ms"]
    assert lat["muestras"] == 1
    assert lat["p50"] == lat["p95"] == lat["max"] == 40.0


def test_la_ventana_conserva_solo_las_ultimas_latencias():
    m = MetricasServicio(ventana=3)
    for ms in (900.0, 800.0, 10.0, 20.0, 30.0):
        m.registrar("/predecir", 200, ms)
    r = m.resumen()["rutas"]["/predecir"]
    assert r["solicitudes"] == 5                 # los conteos no tienen ventana
    assert r["latencia_ms"]["muestras"] == 3
    assert r["latencia_ms"]["max"] == 30.0


def test_volumen_total_y_tiempo_activo():
    ahora = [1000.0]
    m = MetricasServicio(reloj=lambda: ahora[0])
    m.registrar("/salud", 200, 1.0)
    m.registrar("/predecir", 200, 5.0)
    ahora[0] = 1060.0
    r = m.resumen()
    assert r["solicitudes_total"] == 2
    assert r["segundos_activo"] == 60.0
    assert r["desde_utc"] == "1970-01-01T00:16:40+00:00"
