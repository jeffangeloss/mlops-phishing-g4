# Escenario automatizado: cifras de los registros

Generado por `src/metricas_pipeline.py` el 2026-12-01T20:44:33+00:00 con los registros de GitHub Actions del repositorio `jeffangeloss/mlops-phishing-g4` y con el registro de modelos de DagsHub. No se edita a mano; para actualizarlo, se vuelve a correr el script. Es la columna «después» de `docs/linea_base.md`.

## Resumen por indicador

| Indicador | Valor | Fuente |
|---|---|---|
| Tiempo de entrenamiento y evaluación | Mediana de 2,68 min (2,35 a 5,57) en 4 ejecuciones exitosas del CT, desde que arranca hasta que la versión queda registrada con sus compuertas. Dentro de ese tiempo, el pipeline (datos, entrenamiento, evaluación y registro) toma una mediana de 58,3 s | Ejecuciones del workflow CT y métrica `duracion_corrida_s` de cada versión |
| Tiempo de despliegue | Mediana de 3,3 min (3,03 a 3,8) en 7 despliegues verificados, desde el pedido hasta que el servicio sirve la imagen nueva. Render tarda una mediana de 40,8 s desde el deploy hook | Ejecuciones del workflow CD |
| Tiempo de reversión a la versión anterior | 3,08 min en produccion, de la versión 2 a la 1 (ejecución 46546044063) | Ejecuciones del workflow CD |
| Versiones con linaje completo (datos, código, parámetros, entorno y ficha) | 4 de 4 | Registro de modelos (`comun.linaje_completo`) |
| Modelo guardado y versionado | 4 versiones en el registro, cada una con su modelo, su ficha, su curva de umbral y su matriz de confusión | Registro de modelos |
| Corridas repetidas con predicciones idénticas | versiones 1, 2, 3 y 4, con las probabilidades de prueba idénticas bit a bit | Etiqueta `huella_predicciones` |
| Versiones detenidas por las compuertas G3 a G5 | ninguna | Etiqueta `compuertas_automaticas` |
| Decisiones de G6 | ejecución 46740125085 (2026-12-01): G6 exige una persona distinta de quien entrenó (jeffangeloss); ejecución 46528348842 (2026-11-30): Versión 2 aprobada por FernandoAsto04 y promovida a 'preproduccion' (antes: v1); ejecución 46526603322 (2026-11-30): Versión 1 aprobada por FernandoAsto04 y promovida a 'preproduccion' (antes: v1); ejecución 46504994437 (2026-11-30): Versión 1 aprobada por FernandoAsto04 y promovida a 'preproduccion' | Ejecuciones del workflow Aprobación G6 |

## Ejecuciones de GitHub Actions

| Workflow | Ejecuciones | Exitosas | Fallidas | Automáticas | A pedido | Mediana (min) |
|---|---|---|---|---|---|---|
| CI | 30 | 30 | 0 | 29 | 1 | 1,02 |
| CT | 4 | 4 | 0 | 2 | 2 | 2,68 |
| CD | 7 | 7 | 0 | 1 | 6 | 3,3 |
| Imagen Docker | 11 | 11 | 0 | 11 | 0 | 2,32 |
| Aprobación G6 | 4 | 3 | 1 | 0 | 4 | 1,13 |
| Monitoreo | 4 | 4 | 0 | 0 | 4 | 0,33 |

## Despliegues en Render

| Inicio (UTC) | Entorno | Versión | Tipo | Imagen | Imagen verificada | Total (min) | Render (s) | Ejecución |
|---|---|---|---|---|---|---|---|---|
| 2026-11-30T15:43:04Z | staging | 1 | primer despliegue | `v1-741c37d` | sí | 3,48 | 43,2 | [46453524982](https://github.com/jeffangeloss/mlops-phishing-g4/actions/runs/46453524982) |
| 2026-11-30T20:24:36Z | produccion | 1 | primer despliegue | `v1-a514c66` | sí | 3,27 | 40,6 | [46505788077](https://github.com/jeffangeloss/mlops-phishing-g4/actions/runs/46505788077) |
| 2026-11-30T21:20:11Z | produccion | 1 | redespliegue | `v1-52c746c` | sí | 3,03 | 38,3 | [46515645174](https://github.com/jeffangeloss/mlops-phishing-g4/actions/runs/46515645174) |
| 2026-11-30T22:10:38Z | staging | 2 | promoción | `v2-6a022f7` | sí | 3,32 | 40,6 | [46524392385](https://github.com/jeffangeloss/mlops-phishing-g4/actions/runs/46524392385) |
| 2026-12-01T00:28:25Z | produccion | 2 | promoción | `v2-6a022f7` | sí | 3,8 | 60,6 | [46545480755](https://github.com/jeffangeloss/mlops-phishing-g4/actions/runs/46545480755) |
| 2026-12-01T00:32:28Z | produccion | 1 | reversión | `v1-6a022f7` | sí | 3,08 | 40,8 | [46546044063](https://github.com/jeffangeloss/mlops-phishing-g4/actions/runs/46546044063) |
| 2026-12-01T09:24:55Z | produccion | 1 | redespliegue | `v1-fc9cd08` | sí | 3,3 | 57,3 | [46616204959](https://github.com/jeffangeloss/mlops-phishing-g4/actions/runs/46616204959) |

## Versiones del registro de modelos

| Versión | Origen | Commit | Datos | Sistema | Huella de predicciones | Recall | Umbral | G3 a G5 | G6 | Linaje | Pipeline (s) |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | ci | `928b79a` | `92c4add3` | Linux 3.11.18 | `064edd4c78` | 0,9805 | 0,36 | pasa | aprobada | completo | 61,2 |
| 2 | ci | `6a022f7` | `92c4add3` | Linux 3.11.18 | `064edd4c78` | 0,9805 | 0,36 | pasa | aprobada | completo | 55,3 |
| 3 | ci | `fc9cd08` | `92c4add3` | Linux 3.11.18 | `064edd4c78` | 0,9805 | 0,36 | pasa | pendiente | completo | 43,0 |
| 4 | ci | `054bf28` | `92c4add3` | Linux 3.11.18 | `064edd4c78` | 0,9805 | 0,36 | pasa | pendiente | completo | 112,5 |
