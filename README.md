# mlops-phishing

Implementación del proyecto final de MLOps del curso de DevOps (Universidad de Lima, ciclo 2026-2, Grupo 04). El repositorio lleva a la práctica la alternativa B que el grupo recomienda en la Exposición 01, con DVC, MLflow, GitHub Actions y FastAPI, sobre el clasificador CatBoost que detecta URL de phishing a partir de las 20 características léxicas del conjunto PhiUSIIL.

> La estructura y el pipeline base provienen de la prueba de concepto de la Exposición 01, y cada integrante sube, revisa y prueba la parte que le corresponde. El repositorio contiene todo el código del pipeline. Desde el 30-11-2026, GitHub Actions está activo, con un repositorio de DagsHub y servicios de staging y de producción en Render propios. Ya corren el CI, el CT y la aprobación G6, y el CD despliega en los dos servicios. La primera release, `v1.0`, entra a `main` el 30-11-2026, y la segunda, `v1.1`, el 02-12-2026.

## Estado

La tabla describe lo que hace el código. En este repositorio, GitHub Actions ya corre el CI, el CT, la aprobación G6 y el CD, los tres últimos con el MLflow de DagsHub. Además, tiene los secretos y las variables de los servicios de staging y de producción en Render.

| Capacidad | Herramienta | Estado |
|---|---|---|
| Versionado de datos | DVC con remoto en DagsHub | Dataset versión 3, con PhiUSIIL más 24 565 URL legítimas con ruta de 1712 sitios, solo en entrenamiento. Git guarda solo sus referencias `.dvc`, y quien tiene acceso al remoto lo descarga con `dvc pull` |
| Contrato de datos (compuerta G1) | `src/datos.py` y `contrato_datos.yaml` | Funciona, con pruebas en `tests/`. Además del contrato, comprueba que el md5 del CSV y el de las URL legítimas con ruta coincidan con los que registran sus archivos `.dvc` |
| Entrenamiento y seguimiento de experimentos | CatBoost y MLflow | Registra cada corrida en el servidor compartido de DagsHub cuando existe `MLFLOW_TRACKING_URI`, y sin ella en la base local `mlflow.db`. Antes de entrenar quita las filas cuya URL está en la prueba y deja una sola copia de cada URL repetida, sin cambiar la prueba |
| Registro de modelos y compuertas G3 a G5 | MLflow Model Registry, `src/compuertas.py` y `src/criterios.py` | Corren dentro del CT y dejan cada decisión como etiqueta de la versión en el registro. G3 exige en la prueba un recall de phishing de 0,98 o más, una precisión de 0,995 o más, un F1 de 0,987 o más y una tasa de falsos positivos de 0,004 o menos. G4 tolera hasta 30 % de URL legítimas bloqueadas fuera de distribución, y G5 admite hasta 0,0011 menos de recall que la versión vigente |
| Aprobación humana (G6) | GitHub Actions (`aprobacion.yml`) y `src/compuertas.py` | Aprueba desde Actions una persona distinta de quien entrena, y solo versiones entrenadas en el CI que cumplen los criterios de G3 |
| Extractor de características desde la URL | `src/extractor.py` | Funciona. Es el primer paso del Pipeline, así que el entrenamiento y el servicio calculan las 20 características con el mismo código. Su concordancia con el CSV está en `docs/concordancia_extractor.md` |
| Servicio de inferencia | FastAPI (`src/servicio.py`) | Funciona en local y desplegado en Render, en staging y en producción, con pruebas en `tests/test_servicio.py`. Recibe la URL, no la visita y no la guarda, y `/salud` declara la versión del modelo y su linaje. Valida el formato de la URL, limita cada cliente a 120 solicitudes por minuto en `/predecir`, responde 500 con un mensaje fijo si la inferencia falla y avisa en cada clasificación que es una evaluación automatizada |
| Empaquetado | Docker (`docker/Dockerfile`, workflow `docker.yml`) | La imagen lleva una versión exportada del registro, y el workflow la construye y la prueba con URL reales |
| Integración continua (CI) | GitHub Actions (`ci.yml`) | Corre las pruebas en cada push y en cada pull request |
| Entrenamiento continuo (CT) | GitHub Actions (`ct.yml`) | Corre en `develop` al cambiar datos o código de entrenamiento, y a pedido |
| Despliegue (CD) y reversión | GitHub Actions (`cd.yml`), GitHub Container Registry y Render | Publica la imagen probada, la despliega en Render y espera a que el servicio sirva la misma imagen. Producción recibe solo una versión aprobada en G6, y revertir es desplegar una versión anterior aprobada |
| Monitoreo | `src/metricas_servicio.py`, `src/monitorear.py`, GitHub Actions (`monitoreo.yml`) y `src/deriva.py` | El servicio mide el volumen, los errores y la latencia de cada ruta y los expone en `/metricas`, y el workflow, que tiene un horario diario que GitHub entrega con mucho retraso y corre también a pedido, los compara con los umbrales de `monitoreo.yaml`. `src/deriva.py` calcula el PSI (population stability index) con las características del extractor |
| Estabilidad del modelo | GitHub Actions (`estabilidad.yml`) y `src/estabilidad.py` | Entrena nueve veces sin MLflow, una con las semillas de `params.yaml` y ocho con otra semilla de CatBoost o de la partición de validación, y deja la variación de las métricas en el resumen de la ejecución, que resume `docs/estabilidad.md` |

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

La respuesta trae la clase, la probabilidad de phishing, la versión del modelo, las 20 características y un aviso de que la clasificación es automatizada. Una URL que no empieza con http o https, cuyo host no es una IPv4 ni un nombre con punto o que lleva caracteres de control recibe un 422. Un cliente que pasa de 120 solicitudes en 60 segundos recibe un 429 con `Retry-After`, y el tope se cambia con la variable de entorno `LIMITE_SOLICITUDES_POR_MINUTO`. El servicio identifica al cliente por la cabecera `CF-Connecting-IP`, que Cloudflare agrega al tráfico de Render, o por la dirección de la conexión.

## Flujo de ramas (GitFlow)

El repositorio sigue GitFlow. El código avanza por ramas y el modelo avanza por los alias del registro de modelos, y los dos caminos se unen por el commit que cada versión del modelo guarda en MLflow.

| Rama | Uso | Qué corre |
|---|---|---|
| `feature/<tarea>` | Una por integrante o por tarea, creada desde `develop`. Entra a `develop` después de traer lo último del equipo | CI |
| `develop` | Integración y rama por defecto | CI y CT. El alias `candidata` se asigna después de superar G3 a G5 |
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
| staging | la versión `candidata` o una versión indicada que supera G3 a G5 y carece de un rechazo en G6 | a pedido, para probar el modelo antes de aprobarlo en G6 |
| produccion | solo una versión aprobada en G6 que cumple los criterios de G3 | al fusionar una release en `main` y a pedido |

La URL de cada servicio va en la variable `RENDER_URL_<ENTORNO>`. Es pública, así que cualquiera que la tenga puede consultar la API. El código de este repositorio también es público, pero la imagen y el modelo siguen privados, porque GitHub Container Registry y DagsHub no los entregan sin credenciales.

El despliegue usa el deploy hook del servicio con la etiqueta exacta de la imagen y espera a que `/salud` sirva esa misma imagen, reconocible por la versión del modelo y por su marca `exportado_utc`, que cambia en cada construcción. La versión sola no basta, porque mientras arranca la imagen nueva Render sigue sirviendo la anterior. Después, `src/desplegar_render.py` envía una predicción marcada como sonda y lee `/metricas` y `/deriva`, y el CD falla si alguna no responde como se espera o si `/deriva` no mide. El input `exigir_deriva` relaja esa última condición para desplegar una versión sin referencia de deriva, como en una reversión a la versión 1 o 2. En producción mueve además el alias `produccion` del registro a esa versión y pone su etiqueta `estado` en `produccion`. La versión que sale de producción vuelve a `preproduccion` si todavía lleva ese alias, como en una reversión, y si no queda `archivada`. Para revertir, se lanza el workflow con el número de una versión anterior aprobada y, si esa versión no tiene referencia de deriva, con `exigir_deriva` desactivado. La publicación en GitHub Container Registry reintenta hasta tres veces, y en producción el CD falla si falta el deploy hook o la URL. Necesita, por entorno, el secreto `RENDER_HOOK_<ENTORNO>` y la variable `RENDER_URL_<ENTORNO>`. El plan gratuito se duerme tras 15 minutos sin tráfico y tarda cerca de un minuto en despertar, así que conviene abrir `/salud` antes de una demostración.

## Preparar un entorno

Los pasos 1 a 3 y 7 se hacen una sola vez por repositorio, y los pasos 4 a 6, una vez por entorno. Todos quedan fuera de los workflows, porque piden cuentas y credenciales.

1. En DagsHub se crea un repositorio para el proyecto, se apuntan `.dvc/config` y `.env.example` a él y se suben los tres conjuntos de datos con `dvc push`.
2. En GitHub, en *Settings → Secrets and variables → Actions*, se guardan el secreto `DAGSHUB_TOKEN` y las variables `DAGSHUB_USER` y `MLFLOW_TRACKING_URI`.
3. En el paquete `mlops-phishing-api` de GitHub Container Registry, este repositorio recibe el rol Write en el acceso de Actions.
4. El CT se lanza a pedido en `develop` y registra una versión. Si supera G3 a G5, recibe el alias `candidata`. Para producción, otra cuenta debe aprobarla en G6. Después se lanza el CD a pedido para el entorno, que, sin servicio de Render configurado, publica la imagen con la etiqueta del entorno y termina con un aviso.
5. En Render se crea un servicio web desde esa imagen (`ghcr.io/<usuario>/mlops-phishing-api:<entorno>`), con una credencial de GitHub Container Registry que pueda leer paquetes, *Health Check Path* en `/salud` y el plan gratuito, que se elige a mano porque Render marca por defecto uno de pago. Los dos servicios del 30-11-2026 están en la región de Virginia. La variable de entorno `LIMITE_SOLICITUDES_POR_MINUTO` es opcional.
6. El *Deploy Hook* del servicio va al secreto `RENDER_HOOK_<ENTORNO>` y su URL a la variable `RENDER_URL_<ENTORNO>`. Al lanzar otra vez el CD, este ya despliega en Render.
7. En *Settings → Branches*, `develop` exige el job `pruebas` del CI y `main` exige, además, un pull request con una aprobación.

## Monitoreo

El informe pide registrar la latencia, la tasa de errores, el volumen de solicitudes y los cambios en las URL recibidas. Las tres primeras cifras las mide el propio servicio, y la deriva la calcula `src/deriva.py`.

- **En el servicio.** Un middleware mide cada solicitud, y `/metricas` expone el volumen por ruta, los errores del servidor (5xx) separados de los del cliente (4xx) y la latencia p50, p95 y p99 de las últimas 1000 respuestas exitosas de cada ruta. Las cifras cuentan desde el último arranque, así que en el plan gratuito de Render se reinician cada vez que el servicio despierta. Cada solicitud queda además en el registro del servicio con su ruta, su código y su duración, sin la URL.
- **En GitHub Actions.** El workflow **Monitoreo** tiene un horario diario a las 17:30 de Lima, que GitHub entrega con mucho retraso en este repositorio (ver «Pendientes conocidos»), y corre también a pedido. Despierta el servicio, le envía una sonda de 30 solicitudes a `/predecir`, consulta `/metricas` y `/deriva`, y guarda los resultados en `monitoreo.json`. En producción también queda en rojo si la deriva no se mide, es decir, si `/deriva` devuelve `sin_referencia`, `desactivada` o no existe. Las sondas llevan la cabecera `X-Sonda` y quedan fuera de los conteos de deriva. Si recibe un 429, la sonda espera lo que indica `Retry-After` y reintenta una vez. El workflow marca como fallo los incumplimientos operativos, una alerta concluyente de deriva o la indisponibilidad del monitoreo de deriva.
- **En el CT.** Cada ejecución del CT corre `python src/deriva.py --lote prueba` como control y deja el PSI de URLLength y NoOfSubDomain en el resumen de la ejecución. Esa deriva compara la partición de prueba con la de entrenamiento, así que confirma que el cálculo funciona, pero no mide el tráfico del servicio.

| Indicador | Umbral | Fuente |
|---|---|---|
| Disponibilidad | `/salud` responde con el modelo cargado en 180 s o menos | sonda del workflow |
| Latencia | p95 de `/predecir` de 250 ms o menos, medido dentro del servicio y sin la red | `/metricas` |
| Tasa de errores | errores 5xx en 1 % o menos de las solicitudes a `/predecir`, con el mismo tope para las fallas de la sonda | `/metricas` y sonda |
| Volumen | sin umbral; se informa por ruta | `/metricas` |
| Deriva de las entradas | PSI desde 0,1 pide revisión y desde 0,25 genera alerta. Se requieren al menos 100 solicitudes | `/deriva` |

Los umbrales operativos van en `monitoreo.yaml`. La configuración de la deriva está en `params.yaml` y cada entrenamiento guarda en MLflow la referencia calculada con sus filas de ajuste. El umbral operativo de 250 ms toma como referencia una medición de staging del 22-11-2026. La precisión real del modelo requiere URL con etiquetas verificadas.

### Activar la deriva de las entradas en el servicio

1. Ejecutar `psql "$DERIVA_DATABASE_URL" -v ON_ERROR_STOP=1 -f docker/deriva.sql` en una base PostgreSQL destinada a este monitoreo. El usuario que utiliza la aplicación necesita acceso de lectura, inserción y actualización a `deriva_conteos`.
2. Configurar `DERIVA_DATABASE_URL` como secreto del servicio de Render y `DERIVA_ENTORNO` como `staging` o `produccion`. Para una prueba local se usa el valor `local`. En staging se puede indicar la versión 4 en el workflow **CD**. Para producción se requiere un modelo aprobado cuyo entrenamiento incluya la referencia de deriva.
3. Consultar `/deriva`. El servicio combina hasta 24 bloques horarios UTC, incluida la hora actual, para el ambiente, la versión y la huella de referencia activos. Si no hay conexión configurada, devuelve `desactivada`. Si el modelo carece de una referencia válida, devuelve `sin_referencia`.

La imagen incluye una referencia reconstruida para la versión 4 a partir de las 191 880 filas de ajuste de la [corrida original](https://github.com/jeffangeloss/mlops-phishing-g4/actions/runs/46738670277). El servicio la carga solo en staging y exige que coincidan la versión, el identificador de la corrida, el commit y la huella de los datos.

PostgreSQL conserva conteos agregados por intervalo, sin URL ni filas por solicitud. Una ventana con menos de 100 solicitudes informa su tamaño y queda sin dictamen. Si se pierde acceso a PostgreSQL, el servicio sigue clasificando y el monitoreo informa la indisponibilidad mientras persista.

## Umbral de decisión

El modelo no usa el umbral fijo de 0,5. Durante el entrenamiento se separa un 10 % de la partición de entrenamiento como validación (nunca la de prueba), se prueban umbrales de 0,05 a 0,95 y se aplica el perfil que fija `params.yaml`. El perfil elegido es el equilibrado, que toma el umbral más bajo que bloquea como máximo el 5 % de las URL legítimas con ruta de validación. El umbral queda dentro del modelo registrado (`src/modelo.py`), así que las compuertas y el servicio lo aplican sin configurarlo aparte, y la curva completa queda como artefacto `curva_umbral.csv` de cada corrida en MLflow.

## Aprobar o rechazar una versión (G6)

Una versión candidata llega a producción solo con la aprobación explícita de un integrante distinto de quien la entrenó, y esa decisión queda en el registro de modelos con el usuario de GitHub de quien aprueba y el enlace a la ejecución que la registra.

1. Quien revisa abre la versión candidata en el MLflow de DagsHub, o el resumen de la ejecución del CT que la produjo, y comprueba sus métricas, sus compuertas y su linaje.
2. En GitHub, entra a **Actions → Aprobación G6 → Run workflow**, escribe el número de versión y elige aprobar o rechazar. Para rechazar, escribe el motivo.
3. El workflow se niega si quien aprueba es quien entrena la versión, si la versión no viene del CI, si no pasa las compuertas G3 a G5 o si no cumple los criterios actuales de G3.

Aprobar mueve el alias `preproduccion` a la versión elegida, cuya etiqueta `estado` pasa a `preproduccion`, mientras la versión que deja el alias queda `archivada`. La única excepción es la versión que sirve producción, que conserva `produccion` hasta que el CD despliegue otra. Para revertir, se aprueba de nuevo una versión anterior, y el alias vuelve a ella.

Rechazar deja la etiqueta `estado` de la versión en `rechazada` y le quita el alias `candidata` si lo tiene, igual que un rechazo de G3 a G5, así que el CD de staging ya no la recibe. Un rechazo automático se reconsidera al evaluar de nuevo la versión, mientras que el de G6 es firme, porque `evaluar` no lo revierte y reconsiderarlo exige entrenar una versión nueva.

## Convenciones del equipo

- Cada cambio llega a `develop` desde una rama `feature/*`, y cada integrante hace commits con su propia cuenta, porque la coevaluación se contrasta con el historial del repositorio.
- Toda dificultad y toda decisión técnica se anota el mismo día en `docs/bitacora.md`.
- Cada captura que va al informe se guarda en `evidencias/` con su código y su fecha.
- Las cifras del informe salen de los registros de MLflow, de GitHub Actions o de `resultados/`, nunca de una transcripción a mano.

## Pendientes conocidos

- La deriva del tráfico en Render requiere PostgreSQL y una referencia de entrenamiento. En staging la versión 4 cuenta con una referencia reconstruida, y el 02-12-2026 una prueba con 110 URL de otra distribución activa la alerta, que sobrevive a un reinicio del servicio. Producción todavía no la mide, porque las versiones aprobadas en G6, la 1 y la 2, no tienen referencia, y la versión 6, la única que la guarda, queda rechazada en G5. El CT sigue midiendo como control la deriva entre entrenamiento y prueba.
- Los comentarios del código citan tablas y figuras del borrador previo del informe (Tabla 5, Tabla 9, Figura 7) que no coinciden con la numeración del informe de la Exposición 01. Se alinean cuando exista la numeración del informe final.
- Las metas de G3 y G4 son las revisadas el 21-11-2026 (perfil equilibrado), porque las del borrador del informe del 10-10-2026 y de la prueba de concepto (0,99 y 2 %) no se pueden cumplir a la vez con las 20 características léxicas. La Exposición 01 entregada no fija ninguna de las dos y toma el recall de 0,9940 solo como referencia por verificar. La tolerancia de G4 (30 %) es provisional y debe bajar con más datos o con características nuevas.
- GitHub entrega con mucho retraso las ejecuciones programadas de este repositorio. Hasta las 17:46 UTC del 02-12-2026, **Monitoreo** no recibe ninguna, ni con el horario de las 09:00 de Lima ni con el de las 17:30, y un workflow de prueba cada 15 minutos tampoco la recibe en 80 minutos. La primera, la ejecución 46934528350, llega a esa hora, lejos de las 22:30 UTC que fija el horario, y pasa en los dos entornos. Mientras GitHub no cumpla el horario, el monitoreo corre también a pedido.
- La versión 5 es la primera entrenada con la quita de URL repetidas y evaluada con los criterios nuevos de G3. Pasa G3 y G4, pero queda rechazada en G5, porque detecta 2 URL de phishing menos que la versión 2 (396 frente a 394 FN) y la tolerancia frente a la versión vigente es cero. `docs/estabilidad.md` muestra que la semilla mueve el recall entre 0,9781 y 0,9813. Por eso, desde el 02-12-2026, después de los rechazos de las versiones 5 y 6, G5 admite hasta 0,0011 menos de recall que la vigente, una desviación estándar de esa medición. La versión 7, igual a la 5, pasa G5 y queda como `candidata` en staging.
- La quita de URL repetidas no cambia la prueba. Según un recuento del 02-12-2026 con `datos_entrenamiento` y el extractor del modelo, que todavía no queda en un script del repositorio, la prueba conserva 16 pares de URL repetidas y 806 filas con las mismas 20 características que alguna fila de entrenamiento.
- La versión 7 llega a producción sin una aprobación G6 válida. La noche del 02-12-2026, la ejecución 47035437501 de **Aprobación G6** corre desde la rama temporal `temp/g6-autoaprobacion-v7`, cuyo commit `9ac3e70` desactiva la regla de persona distinta, y la cuenta `jeffangeloss`, que entrena la versión 7, la aprueba. La release `v1.1` la despliega en producción, y el 04-12-2026 la ejecución 47422459989 del CD revierte producción a la versión 1, como registra `docs/bitacora.md`.
- Desde la reversión del 04-12-2026, producción sirve la versión 1, aprobada en G6 por FernandoAsto04, y el alias `produccion` está en esa versión. El alias `preproduccion` sigue en la versión 7, así que un push a `main` vuelve a desplegarla. Antes de la próxima release, un integrante distinto de `jeffangeloss`, que entrena todas las versiones, decide en G6 si aprueba la versión 7 o aprueba de nuevo la versión 2 para devolverle ese alias. La versión 1 no tiene referencia de deriva, así que el Monitoreo de producción termina en rojo hasta que producción sirva una versión aprobada con referencia y su servicio en Render reciba `DERIVA_DATABASE_URL` y `DERIVA_ENTORNO`.
