# mlops-phishing

Implementación del proyecto final de MLOps del curso de DevOps (Universidad de Lima, ciclo 2026-2, Grupo 04). El repositorio lleva a la práctica la alternativa B que el grupo recomienda en la Exposición 01, con DVC, MLflow, GitHub Actions y FastAPI, sobre el clasificador CatBoost que detecta URL de phishing a partir de las 20 características léxicas del conjunto PhiUSIIL.

> La estructura y el pipeline base provienen de la prueba de concepto de la Exposición 01, y cada integrante sube, revisa y prueba la parte que le corresponde. El repositorio contiene todo el código del pipeline. Desde el 30-11-2026, GitHub Actions está activo, con un repositorio de DagsHub y servicios de staging y de producción en Render propios. Ya corren el CI, el CT y la aprobación G6, y el CD despliega en los dos servicios. La primera release, `v1.0`, entra a `main` el 30-11-2026.

## Estado

La tabla describe lo que hace el código. En este repositorio, GitHub Actions ya corre el CI, el CT, la aprobación G6 y el CD, los tres últimos con el MLflow de DagsHub. Además, tiene los secretos y las variables de los servicios de staging y de producción en Render.

| Capacidad | Herramienta | Estado |
|---|---|---|
| Versionado de datos | DVC con remoto en DagsHub | Dataset versión 3, con PhiUSIIL más 24 565 URL legítimas con ruta de 1712 sitios, solo en entrenamiento. Git guarda solo sus referencias `.dvc`, y quien tiene acceso al remoto lo descarga con `dvc pull` |
| Contrato de datos (compuerta G1) | `src/datos.py` y `contrato_datos.yaml` | Funciona, con pruebas en `tests/`. Además del contrato, comprueba que el md5 del CSV y el de las URL legítimas con ruta coincidan con los que registran sus archivos `.dvc` |
| Entrenamiento y seguimiento de experimentos | CatBoost y MLflow | Registra cada corrida en el servidor compartido de DagsHub cuando existe `MLFLOW_TRACKING_URI`, y sin ella en la base local `mlflow.db` |
| Registro de modelos y compuertas G3 a G5 | MLflow Model Registry y `src/compuertas.py` | Corren dentro del CT, con las metas revisadas del perfil equilibrado (G3 ≥ 0,98 y G4 ≤ 30 %), y dejan cada decisión como etiqueta de la versión en el registro |
| Aprobación humana (G6) | GitHub Actions (`aprobacion.yml`) y `src/compuertas.py` | Aprueba desde Actions una persona distinta de quien entrena, y solo versiones entrenadas en el CI |
| Extractor de características desde la URL | `src/extractor.py` | Funciona. Es el primer paso del Pipeline, así que el entrenamiento y el servicio calculan las 20 características con el mismo código. Su concordancia con el CSV está en `docs/concordancia_extractor.md` |
| Servicio de inferencia | FastAPI (`src/servicio.py`) | Funciona en local y desplegado en Render, en staging y en producción, con pruebas en `tests/test_servicio.py`. Recibe la URL, no la visita y no la guarda, y `/salud` declara la versión del modelo y su linaje |
| Empaquetado | Docker (`docker/Dockerfile`, workflow `docker.yml`) | La imagen lleva una versión exportada del registro, y el workflow la construye y la prueba con URL reales |
| Integración continua (CI) | GitHub Actions (`ci.yml`) | Corre las pruebas en cada push y en cada pull request |
| Entrenamiento continuo (CT) | GitHub Actions (`ct.yml`) | Corre en `develop` al cambiar datos o código de entrenamiento, y a pedido |
| Despliegue (CD) y reversión | GitHub Actions (`cd.yml`), GitHub Container Registry y Render | Publica la imagen probada, la despliega en Render y espera a que el servicio sirva la misma imagen. Producción recibe solo una versión aprobada en G6, y revertir es desplegar una versión anterior aprobada |
| Monitoreo | `src/metricas_servicio.py`, `src/monitorear.py`, GitHub Actions (`monitoreo.yml`) y `src/deriva.py` | El servicio mide el volumen, los errores y la latencia de cada ruta y los expone en `/metricas`, y el workflow, programado a diario y lanzado también a pedido, los compara con los umbrales de `monitoreo.yaml`. `src/deriva.py` calcula el PSI (population stability index) con las características del extractor |

## Estructura

```text
mlops-phishing/
├── src/                  etapas del pipeline (datos, entrenar, compuertas, servicio, monitoreo)
├── tests/                pruebas automatizadas que corre el CI
├── .github/workflows/    workflows de GitHub Actions
├── docker/               Dockerfile del servicio
├── data/raw/             datos versionados con DVC (git guarda solo el archivo .dvc)
├── docs/                 bitácora, línea base manual y cifras del escenario automatizado
├── evidencias/           capturas numeradas para el informe
├── dvc.yaml              DAG del pipeline: datos -> entrenar -> compuertas
├── params.yaml           semillas, partición, umbrales y rutas
├── monitoreo.yaml        umbrales del monitoreo operativo del servicio
├── requirements*.txt     dependencias con versiones fijadas (Python 3.11)
└── requirements*.lock    las mismas versiones con sus hashes, que instalan la imagen del servicio y los workflows de CI, CT, aprobación, Imagen Docker y CD
```

## Puesta en marcha

El proyecto fija Python 3.11 porque catboost 1.2.8 y scikit-learn 1.5.2 son la combinación probada. Con [uv](https://docs.astral.sh/uv/) instalado, la preparación del entorno toma unos minutos.

```bash
uv venv --python 3.11 .venv
source .venv/bin/activate              # Windows: .venv\Scripts\Activate.ps1
uv pip install -r requirements-dev.txt
```

El CSV vive en el remoto de DVC en DagsHub, que es privado. Quien tiene acceso lo descarga con `dvc pull`, después de guardar su token en `.dvc/config.local`; quien no lo tiene copia `PhiUSIIL_Phishing_URL_Dataset.csv` a `data/raw/`, y la compuerta G1 comprueba que su md5 coincida con el que registra `data/raw/PhiUSIIL_Phishing_URL_Dataset.csv.dvc`.

Sin la variable `MLFLOW_TRACKING_URI`, el pipeline registra en la base local `mlflow.db` y no consume corridas de DagsHub. Para registrar en el servidor compartido se cargan las variables de `.env` (ver `.env.example`) con `set -a && source .env && set +a`.

```bash
dvc pull                    # descarga el CSV versionado desde DagsHub
pytest                      # pruebas del contrato de datos, las métricas y el resumen
python src/datos.py         # compuerta G1 y huella SHA-256 del CSV
dvc dag                     # muestra el DAG del pipeline
dvc repro                   # corre las etapas cuyas dependencias cambiaron
python src/concordancia.py  # compara el extractor con las características del CSV
```

Las URL legítimas con ruta (`data/raw/legitimas_con_ruta.csv`) también se descargan con `dvc pull` junto con el CSV, y se reconstruyen con `python src/construir_legitimas.py` (configuración en `fuentes_legitimas.yaml`), aunque el resultado puede variar si los sitemaps cambian.

El conjunto fuera de distribución de G4 (`data/fuera_distribucion.csv`) se descarga con `dvc pull` junto con el CSV. Para reconstruirlo desde los sitemaps de `fuentes_ood.yaml` se usa `python src/construir_ood.py`, aunque el resultado puede variar si los sitemaps cambian; la versión que usa G4 es la que guarda DVC.

Para probar el servicio en local, con una versión aprobada en el registro:

```bash
uvicorn servicio:app --app-dir src --port 8000
curl -X POST http://127.0.0.1:8000/predecir -H 'Content-Type: application/json' -d '{"url": "https://www.handisport.org"}'
```

## Flujo de ramas (GitFlow)

El repositorio sigue GitFlow. El código avanza por ramas y el modelo avanza por los alias del registro de modelos, y los dos caminos se unen por el commit que cada versión del modelo guarda en MLflow.

| Rama | Uso | Qué corre |
|---|---|---|
| `feature/<tarea>` | Una por integrante o por tarea, creada desde `develop`. Entra a `develop` después de traer lo último del equipo | CI |
| `develop` | Integración y rama por defecto | CI y CT, que registra versiones `candidata` |
| `release/<versión>` | Se crea desde `develop` para preparar una entrega y solo admite correcciones. Entra a `main` y vuelve a `develop` | CI |
| `main` | Producción. Solo recibe `release/*` y `hotfix/*`, y cada entrega lleva su etiqueta (`v1.0`) | CD del modelo aprobado |
| `hotfix/<tema>` | Corrección urgente creada desde `main`. Vuelve a `main` y a `develop` | CI |

El modelo pasa de `candidata` a `preproduccion` con la aprobación G6 y de `preproduccion` a `produccion` con el despliegue. En `main` no se reentrena, porque producción recibe la misma versión que ya pasó las compuertas y la aprobación.

Cada integrante integra su rama a `develop` después de traer lo último del equipo, así que su rama siempre contiene el trabajo de los demás. Desde el 30-11-2026, `develop` exige el job `pruebas` del CI en verde, y `main` exige además un pull request con una aprobación, por lo que no admite el push directo. Ninguna de las dos admite el push forzado ni el borrado, y la protección no se aplica a los administradores del repositorio.

```bash
git switch -c feature/mi-tarea origin/develop
# después de los commits
git fetch origin
git merge --no-edit origin/develop
git push -u origin feature/mi-tarea
# esperar a que el job pruebas quede en verde en la rama
git push origin HEAD:develop
```

GitHub rechaza el último push si el job `pruebas` todavía no está en verde en ese commit o si `develop` ya tiene un commit que la rama no trae. En el segundo caso se repiten el `git fetch` y el `git merge`, se sube de nuevo la rama y se espera otra vez el job `pruebas` antes de subir a `develop`.

## Imagen Docker

La imagen empaqueta el servicio con una sola versión del modelo, exportada del registro con su linaje (`modelo/version.json`), así que revertir equivale a desplegar la imagen de la versión anterior. Usa Python 3.11.18, fijado por digest, `mlflow-skinny` en lugar de MLflow completo, un usuario sin privilegios y un chequeo de salud. El workflow **Imagen Docker** la construye y la prueba en cada cambio del servicio.

```bash
python src/exportar_modelo.py --alias candidata --destino modelo   # con las variables de .env cargadas
docker build -f docker/Dockerfile -t mlops-phishing-api .
docker run -p 7860:7860 mlops-phishing-api                          # http://127.0.0.1:7860/docs
```

## Despliegue en Render (CD)

El workflow **CD** construye la imagen con el modelo exportado, la prueba, la publica en GitHub Container Registry (privado, `ghcr.io/<usuario>/mlops-phishing-api`) y despliega exactamente esa imagen en Render, que la ejecuta en su plan gratuito. Cada imagen lleva la etiqueta `v<versión>-<commit>`, así que en Render queda claro qué modelo y qué código corren. Hay dos entornos, cada uno con su servicio de Render:

| Entorno | Modelo que recibe | Cuándo corre |
|---|---|---|
| staging | la versión `candidata` (o la que se indique) | a pedido, para probar el modelo antes de aprobarlo en G6 |
| produccion | solo una versión aprobada en G6 | al fusionar una release en `main` y a pedido |

La URL de cada servicio va en la variable `RENDER_URL_<ENTORNO>`. Es pública, así que cualquiera que la tenga puede consultar la API. El código de este repositorio también es público, pero la imagen y el modelo siguen privados, porque GitHub Container Registry y DagsHub no los entregan sin credenciales.

El despliegue usa el deploy hook del servicio con la etiqueta exacta de la imagen y espera a que `/salud` sirva esa misma imagen, reconocible por la versión del modelo y por su marca `exportado_utc`, que cambia en cada construcción. La versión sola no basta, porque mientras arranca la imagen nueva Render sigue sirviendo la anterior. En producción mueve además el alias `produccion` del registro a esa versión y pone su etiqueta `estado` en `produccion`. La versión que sale de producción vuelve a `preproduccion` si todavía lleva ese alias, como en una reversión, y si no queda `archivada`. Para revertir, se lanza el workflow con el número de una versión anterior aprobada. Necesita, por entorno, el secreto `RENDER_HOOK_<ENTORNO>` y la variable `RENDER_URL_<ENTORNO>`. El plan gratuito se duerme tras 15 minutos sin tráfico y tarda cerca de un minuto en despertar, así que conviene abrir `/salud` antes de una demostración.

## Monitoreo

El informe pide registrar la latencia, la tasa de errores, el volumen de solicitudes y los cambios en las URL recibidas. Las tres primeras cifras las mide el propio servicio, y la deriva la calcula `src/deriva.py`.

- **En el servicio.** Un middleware mide cada solicitud, y `/metricas` expone el volumen por ruta, los errores del servidor (5xx) separados de los del cliente (4xx) y la latencia p50, p95 y p99 de las últimas 1000 respuestas exitosas de cada ruta. Las cifras cuentan desde el último arranque, así que en el plan gratuito de Render se reinician cada vez que el servicio despierta. Cada solicitud queda además en el registro del servicio con su ruta, su código y su duración, sin la URL.
- **En GitHub Actions.** El workflow **Monitoreo** está programado todos los días a las 17:30 de Lima y corre también a pedido. Despierta el servicio, le envía una sonda de 30 solicitudes a `/predecir`, lee `/metricas` y compara las cifras con `monitoreo.yaml`. Si el servicio no despierta a tiempo o si la latencia o la tasa de errores superan su umbral, el workflow queda en rojo y GitHub avisa por correo. La sonda marca sus solicitudes con la cabecera `X-Sonda`, y el servicio no las suma al lote de deriva.
- **En el CT.** Cada ejecución del CT corre `python src/deriva.py --lote prueba` como control y deja el PSI de URLLength y NoOfSubDomain en el resumen de la ejecución. Esa deriva compara la partición de prueba con la de entrenamiento, así que confirma que el cálculo funciona, pero no mide el tráfico del servicio.

| Indicador | Umbral | Fuente |
|---|---|---|
| Disponibilidad | `/salud` responde con el modelo cargado en 180 s o menos | sonda del workflow |
| Latencia | p95 de `/predecir` de 250 ms o menos, medido dentro del servicio y sin la red | `/metricas` |
| Tasa de errores | errores 5xx en 1 % o menos de las solicitudes a `/predecir`, con el mismo tope para las fallas de la sonda | `/metricas` y sonda |
| Volumen | sin umbral; se informa por ruta | `/metricas` |
| Deriva | PSI menor que 0,1 estable; desde 0,25, alerta | `src/deriva.py` |

Los umbrales van en `monitoreo.yaml` y no en `params.yaml`, porque un cambio en `params.yaml` dispara el CT. El de latencia sale de una medición de staging en Render del 22-11-2026, que no se hace en este repositorio, con un p95 de 88,3 ms en 200 solicitudes a `/predecir`, medido dentro del servicio. El umbral de 250 ms queda cerca de tres veces el p95 medido. La precisión real del modelo no se monitorea, porque exige URL con etiqueta verificada.

## Umbral de decisión

El modelo no usa el umbral fijo de 0,5. Durante el entrenamiento se separa un 10 % de la partición de entrenamiento como validación (nunca la de prueba), se prueban umbrales de 0,05 a 0,95 y se aplica el perfil que fija `params.yaml`. El perfil elegido es el equilibrado, que toma el umbral más bajo que bloquea como máximo el 5 % de las URL legítimas con ruta de validación. El umbral queda dentro del modelo registrado (`src/modelo.py`), así que las compuertas y el servicio lo aplican sin configurarlo aparte, y la curva completa queda como artefacto `curva_umbral.csv` de cada corrida en MLflow.

## Aprobar o rechazar una versión (G6)

Una versión candidata llega a producción solo con la aprobación explícita de un integrante distinto de quien la entrenó, y esa decisión queda en el registro de modelos con el usuario de GitHub de quien aprueba y el enlace a la ejecución que la registra.

1. Quien revisa abre la versión candidata en el MLflow de DagsHub, o el resumen de la ejecución del CT que la produjo, y comprueba sus métricas, sus compuertas y su linaje.
2. En GitHub, entra a **Actions → Aprobación G6 → Run workflow**, escribe el número de versión y elige aprobar o rechazar. Para rechazar, escribe el motivo.
3. El workflow se niega si quien aprueba es quien entrenó, si la versión no se entrenó en el CI o si no pasó las compuertas G3 a G5.

Aprobar mueve el alias `preproduccion` a la versión elegida, cuya etiqueta `estado` pasa a `preproduccion`, mientras la versión que deja el alias queda `archivada`. La única excepción es la versión que sirve producción, que conserva `produccion` hasta que el CD despliegue otra. Para revertir, se aprueba de nuevo una versión anterior, y el alias vuelve a ella.

Rechazar deja la etiqueta `estado` de la versión en `rechazada` y le quita el alias `candidata` si lo tiene, igual que un rechazo de G3 a G5, así que el CD de staging ya no la recibe. Un rechazo automático se reconsidera al evaluar de nuevo la versión, mientras que el de G6 es firme, porque `evaluar` no lo revierte y reconsiderarlo exige entrenar una versión nueva.

## Convenciones del equipo

- Cada cambio llega a `develop` desde una rama `feature/*`, y cada integrante hace commits con su propia cuenta, porque la coevaluación se contrasta con el historial del repositorio.
- Toda dificultad y toda decisión técnica se anota el mismo día en `docs/bitacora.md`.
- Cada captura que va al informe se guarda en `evidencias/` con su código y su fecha.
- Las cifras del informe salen de los registros de MLflow, de GitHub Actions o de `resultados/`, nunca de una transcripción a mano.

## Pendientes conocidos

- En Render, el lote de deriva (`resultados/lote_servicio.csv`) queda en el disco de la instancia, que el plan gratuito borra al reiniciarla, así que la deriva del servicio desplegado todavía no se calcula. `src/deriva.py` funciona con la partición de prueba, que el CT mide como control en cada ejecución, y con un lote local.
- Los comentarios del código citan tablas y figuras del borrador previo del informe (Tabla 5, Tabla 9, Figura 7) que no coinciden con la numeración del informe de la Exposición 01. Se alinean cuando exista la numeración del informe final.
- Las metas de G3 y G4 son las revisadas el 21-11-2026 (perfil equilibrado), porque las del borrador del informe del 10-10-2026 y de la prueba de concepto (0,99 y 2 %) no se pueden cumplir a la vez con las 20 características léxicas. La Exposición 01 entregada no fija ninguna de las dos y toma el recall de 0,9940 solo como referencia por verificar. La tolerancia de G4 (30 %) es provisional y debe bajar con más datos o con características nuevas.
- GitHub no crea ninguna ejecución programada en este repositorio. **Monitoreo** no la recibe ni con el horario de las 09:00 de Lima ni con el de las 17:30, ni después de desactivarlo y volver a activarlo el 30-11-2026. El 02-12-2026, un workflow de prueba programado cada 15 minutos, que no despierta ningún servicio, tampoco la recibe en 80 minutos, así que la falla no está en `monitoreo.yml`. Mientras el horario no funcione, el monitoreo corre a pedido.
- Desde la reversión del 30-11-2026, producción sirve la versión 1 y el alias `preproduccion` sigue en la versión 2, así que un push a `main` despliega la versión 2. Para que el alias `preproduccion` vuelva a la versión 1, hace falta aprobarla de nuevo en G6 desde una cuenta distinta de `jeffangeloss`, que la entrena.
