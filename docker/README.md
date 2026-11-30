# Docker

`Dockerfile` construye la imagen del servicio de inferencia. La imagen contiene FastAPI, el extractor de características y una versión del modelo exportada del registro de MLflow con `src/exportar_modelo.py`, junto con su linaje en `modelo/version.json`, de modo que revertir equivale a desplegar la imagen anterior.

La imagen se construye desde la raíz del repositorio (`docker build -f docker/Dockerfile .`) y el workflow `.github/workflows/docker.yml` la prueba en GitHub Actions. Las instrucciones completas están en el README principal.
