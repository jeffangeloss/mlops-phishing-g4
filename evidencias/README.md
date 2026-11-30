# Evidencias

Esta carpeta guarda las capturas y los registros que respaldan el informe. Cada archivo lleva un código correlativo y la fecha, con el formato `E-NN_descripcion_AAAA-MM-DD.png`, y la captura muestra la fecha del sistema cuando la pantalla lo permite.

Antes de guardar una captura se revisa que no muestre tokens, contraseñas ni correos personales.

| Código | Fecha | Qué muestra | Capítulo del informe | Archivo |
|---|---|---|---|---|
| E-01 | 2026-11-21 | Registro de modelos de MLflow con `clasificador-url-phishing`, su versión 1 y el alias `candidata`, modificado el 21-11-2026 a las 08:23 | Cap. 4, registro de modelos | `E-01_mlflow_registro_modelo_v1_candidata_2026-11-21.png` |
| E-02 | 2026-11-21 | Corrida `catboost-20lex-20261121-082258` del experimento `mlops-phishing`, terminada con éxito, con 15,9 s de duración y el modelo que registra | Cap. 4, registro de experimentos | `E-02_mlflow_corrida_entrenamiento_2026-11-21.png` |

La duración de E-02 (15,9 s) es la que mide MLflow mientras la corrida está abierta. La de `resultados/entrenamiento.json` (23,9 s) empieza antes, en la lectura del CSV, y termina con el registro del modelo, así que el informe declara cuál de las dos compara con la línea base.
