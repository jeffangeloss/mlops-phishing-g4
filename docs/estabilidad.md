# Estabilidad del modelo frente a las semillas

La Exposición 01, en la sección 4.7, en el párrafo que empieza «El recall de referencia de 0,9940», recomienda «evaluar la estabilidad de los resultados mediante varias semillas o particiones, cuando los recursos disponibles lo permitan». El workflow Estabilidad (`.github/workflows/estabilidad.yml`) cumple esa recomendación a pedido con `src/estabilidad.py`, que entrena nueve veces el mismo pipeline de `params.yaml` sin registrar nada en MLflow, así que no gasta corridas de DagsHub.

## Diseño

El eje A cambia la semilla de CatBoost (7, 13, 21 y 99) y deja en 42 la semilla de la partición de validación. El eje B cambia la semilla de la partición de validación, que elige el umbral de decisión y además cambia las filas con que se ajusta el modelo, y deja CatBoost en 42. La combinación 42/42 es la de `params.yaml` y se entrena una sola vez. La partición de prueba queda fija con la semilla 42, porque `data/raw/legitimas_con_ruta.csv` se construye excluyendo los dominios de esa prueba, y un nuevo sorteo los mezclaría. Las semillas están en `estabilidad.yaml`, fuera de `params.yaml`, para que cambiarlas no dispare el CT.

## Resultados

La ejecución 46929334813 del 02-12-2026 corre sobre el commit `b0fe077`, con la huella de datos `92c4add35657` que aprueba G1. La Tabla 1 muestra cada entrenamiento, con G4 como porcentaje de las 471 URL legítimas del conjunto fuera de distribución que el modelo bloquea.

Tabla 1. Entrenamientos de la ejecución 46929334813

| Eje | Semilla de CatBoost | Semilla de validación | Umbral | Recall | Precisión | F1 | FN | FP | G4 | Huella de predicciones |
|---|---|---|---|---|---|---|---|---|---|---|
| base | 42 | 42 | 0,37 | 0,9804 | 0,9988 | 0,9895 | 396 | 23 | 22,93 % | `f16c4d99dce5` |
| A | 7 | 42 | 0,36 | 0,9805 | 0,9984 | 0,9894 | 394 | 32 | 22,51 % | `d65589046460` |
| A | 13 | 42 | 0,35 | 0,9813 | 0,9985 | 0,9899 | 377 | 29 | 22,29 % | `f7410c5c76ee` |
| A | 21 | 42 | 0,35 | 0,9808 | 0,9987 | 0,9897 | 387 | 25 | 26,11 % | `3975337b5af7` |
| A | 99 | 42 | 0,36 | 0,9809 | 0,9989 | 0,9898 | 386 | 22 | 21,44 % | `9e14fa1af7d7` |
| B | 42 | 7 | 0,40 | 0,9794 | 0,9988 | 0,9890 | 416 | 23 | 21,23 % | `f83e92e67a6a` |
| B | 42 | 13 | 0,43 | 0,9781 | 0,9988 | 0,9883 | 442 | 24 | 20,38 % | `75627f04411f` |
| B | 42 | 21 | 0,39 | 0,9786 | 0,9988 | 0,9886 | 433 | 24 | 25,69 % | `3c5aff6945aa` |
| B | 42 | 99 | 0,38 | 0,9799 | 0,9988 | 0,9893 | 405 | 24 | 22,29 % | `862380aae4fc` |

La Tabla 2 resume las nueve filas con la desviación estándar muestral.

Tabla 2. Resumen de los nueve entrenamientos

| Métrica | Media | Desviación estándar | Mínimo | Máximo |
|---|---|---|---|---|
| Umbral | 0,38 | 0,026 | 0,35 | 0,43 |
| Recall | 0,9800 | 0,0011 | 0,9781 | 0,9813 |
| Precisión | 0,9987 | 0,00016 | 0,9984 | 0,9989 |
| F1 | 0,9893 | 0,00054 | 0,9883 | 0,9899 |
| FN | 404,0 | 22,18 | 377 | 442 |
| FP | 25,1 | 3,26 | 22 | 32 |
| G4 | 22,76 % | 1,94 % | 20,38 % | 26,11 % |

## Lectura

El recall varía entre 0,9781 y 0,9813, mientras la precisión casi no cambia. Las cuatro semillas de validación distintas de 42 dan un recall menor que 0,98, el piso de G3, porque eligen umbrales más altos, de 0,38 a 0,43. Por eso la media de los nueve entrenamientos, 0,97999, que redondeada da 0,9800, queda apenas por debajo del piso, y ni la media ni el mínimo lo cumplen. El piso de 0,98 se fija el 21-11-2026 sin esta medición, así que queda dentro de la variación que produce la semilla.

Esta variación también ayuda a leer el rechazo de la versión 5 en G5. La versión 5 usa las mismas semillas que la versión 2, pero se entrena sin las 143 filas cuya URL está en la prueba, y detecta 2 URL de phishing menos (396 frente a 394 FN). La tolerancia de G5 frente a la versión vigente es cero en ese momento, mientras la variación por semilla alcanza 65 FN entre el mínimo y el máximo. Por eso, desde el 02-12-2026, G5 admite hasta 0,0011 menos de recall que la vigente, la desviación estándar de la Tabla 2, como margen de no inferioridad. La fila base reproduce las probabilidades de la versión 5 del registro hasta 12 decimales, porque comparte su huella de predicciones `f16c4d99dce5`, y da sus mismas métricas y su mismo umbral.

## Alcance

La medición cubre la variación del entrenamiento y de la elección del umbral con la prueba fija. No mide la incertidumbre que aporta la muestra de prueba, que exigiría otro sorteo de la prueba o un remuestreo de sus predicciones, ni cambia la configuración de CatBoost. Para repetirla, se lanza Actions, Estabilidad, Run workflow sobre `develop`, y el resultado queda en el resumen de la ejecución y en el artefacto `estabilidad-<número de ejecución>`.
