# Escenario automatizado: cifras de los registros

Generado por `src/metricas_pipeline.py` el 2026-11-22T18:31:00+00:00 con los registros de GitHub Actions del repositorio `jeffangeloss/mlops-phishing` y con el registro de modelos de DagsHub. No se edita a mano; para actualizarlo, se vuelve a correr el script. Es la columna «después» de `docs/linea_base.md`.

## Resumen por indicador

| Indicador | Valor | Fuente |
|---|---|---|
| Tiempo de entrenamiento y evaluación | Mediana de 2,57 min (2,37 a 3,28) en 7 ejecuciones exitosas del CT, desde que arranca hasta que la versión queda registrada con sus compuertas. Dentro de ese tiempo, el pipeline (datos, entrenamiento, evaluación y registro) toma una mediana de 58,4 s | Ejecuciones del workflow CT y métrica `duracion_corrida_s` de cada versión |
| Tiempo de despliegue | Mediana de 3,33 min (2,82 a 3,5) en 4 despliegues verificados, desde el pedido hasta que el servicio sirve la imagen nueva. Render tarda una mediana de 40,5 s desde el deploy hook. Queda fuera 1 despliegue anterior a la verificación de la imagen | Ejecuciones del workflow CD |
| Tiempo de reversión a la versión anterior | 3,5 min en staging, de la versión 8 a la 7 (ejecución 45054226436) | Ejecuciones del workflow CD |
| Versiones con linaje completo (datos, código, parámetros, entorno y ficha) | 8 de 8 | Registro de modelos (`comun.linaje_completo`) |
| Modelo guardado y versionado | 8 versiones en el registro, cada una con su modelo, su ficha, su curva de umbral y su matriz de confusión | Registro de modelos |
| Corridas repetidas con predicciones idénticas | versiones 2 y 3; versiones 4 y 5; versiones 7 y 8, con las probabilidades de prueba idénticas bit a bit | Etiqueta `huella_predicciones` |
| Versiones detenidas por las compuertas G3 a G5 | 5, 6 y 7 | Etiqueta `compuertas_automaticas` |
| Decisiones de G6 | ejecución 44914472163 (2026-11-21): G6 exige una persona distinta de quien entrenó (jeffangeloss). | Ejecuciones del workflow Aprobación G6 |

## Ejecuciones de GitHub Actions

| Workflow | Ejecuciones | Exitosas | Fallidas | Automáticas | A pedido | Mediana (min) |
|---|---|---|---|---|---|---|
| CI | 60 | 60 | 0 | 60 | 0 | 1,08 |
| CT | 7 | 7 | 0 | 6 | 1 | 2,57 |
| CD | 8 | 6 | 2 | 0 | 8 | 2,77 |
| Imagen Docker | 10 | 10 | 0 | 10 | 0 | 2,36 |
| Aprobación G6 | 1 | 0 | 1 | 0 | 1 | 0,9 |
| Monitoreo | 1 | 1 | 0 | 0 | 1 | 0,87 |

## Despliegues en Render

| Inicio (UTC) | Entorno | Versión | Tipo | Imagen | Imagen verificada | Total (min) | Render (s) | Ejecución |
|---|---|---|---|---|---|---|---|---|
| 2026-11-21T23:33:36Z | staging | 8 | primer despliegue | `v8-80014d4` | no (anterior al PR #13) | 2,72 | 0,3 | [44962387455](https://github.com/jeffangeloss/mlops-phishing/actions/runs/44962387455) |
| 2026-11-21T23:37:38Z | staging | 8 | redespliegue | `v8-316728d` | sí | 2,82 | 40,4 | [44962716378](https://github.com/jeffangeloss/mlops-phishing/actions/runs/44962716378) |
| 2026-11-22T17:30:16Z | staging | 8 | redespliegue | `v8-7875dec` | sí | 3,15 | 40,5 | [45049800534](https://github.com/jeffangeloss/mlops-phishing/actions/runs/45049800534) |
| 2026-11-22T18:17:28Z | staging | 7 | reversión | `v7-1d3a69e` | sí | 3,5 | 57,6 | [45054226436](https://github.com/jeffangeloss/mlops-phishing/actions/runs/45054226436) |
| 2026-11-22T18:21:35Z | staging | 8 | promoción | `v8-1d3a69e` | sí | 3,5 | 40,3 | [45054620081](https://github.com/jeffangeloss/mlops-phishing/actions/runs/45054620081) |

## Versiones del registro de modelos

| Versión | Origen | Commit | Datos | Sistema | Huella de predicciones | Recall | Umbral | G3 a G5 | G6 | Linaje | Pipeline (s) |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | sin etiqueta | `faad515` | `a236549c` | macOS 3.11.16 | `5e707d3b14` | 0,994 | sin ajustar | pasa | pendiente | completo | 40,1 |
| 2 | sin etiqueta | `a9700a9` | `a236549c` | Linux 3.11.18 | `ea91604619` | 0,9935 | sin ajustar | pasa | pendiente | completo | 45,8 |
| 3 | ci | `f755829` | `a236549c` | Linux 3.11.18 | `ea91604619` | 0,9935 | sin ajustar | pasa | pendiente | completo | 59,0 |
| 4 | ci | `eee0df2` | `a236549c` | Linux 3.11.18 | `192d8c0023` | 0,9947 | sin ajustar | pasa | pendiente | completo | 52,2 |
| 5 | ci | `7ccc18b` | `a236549c` | Linux 3.11.18 | `192d8c0023` | 0,9947 | sin ajustar | no pasa | pendiente | completo | 62,7 |
| 6 | ci | `054e346` | `774403fe` | Linux 3.11.18 | `36b20cd47e` | 0,985 | sin ajustar | no pasa | pendiente | completo | 57,8 |
| 7 | ci | `a5a3992` | `92c4add3` | Linux 3.11.18 | `064edd4c78` | 0,99 | 0,12 | no pasa | pendiente | completo | 73,5 |
| 8 | ci | `41cafef` | `92c4add3` | Linux 3.11.18 | `064edd4c78` | 0,9805 | 0,36 | pasa | pendiente | completo | 48,2 |
