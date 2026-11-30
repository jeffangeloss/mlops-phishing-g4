# Imagen del servicio de inferencia: FastAPI + extractor compartido + modelo aprobado.
#
# El modelo no se entrena aquí: el workflow lo exporta del registro con
# src/exportar_modelo.py a la carpeta modelo/ antes de construir. Cada imagen lleva una
# sola versión del modelo, declarada en modelo/version.json y visible en /salud, así que
# revertir equivale a desplegar la imagen de la versión anterior.
#
# Construcción, desde la raíz del repositorio:
#   python src/exportar_modelo.py --alias candidata --destino modelo
#   docker build -f docker/Dockerfile -t mlops-phishing-api .
#   docker run -p 7860:7860 mlops-phishing-api
#
# El puerto sale de la variable PORT (Render la define, con 10000 por defecto) y, si no
# existe, es 7860.

# Mismo Python que el CI donde se entrena el modelo oficial (3.11.18), fijado por digest
# para que la imagen base no cambie sin que nadie lo note.
FROM python:3.11.18-slim-bookworm@sha256:a83ba18aef0f865b1a4a611c2cf460fe446f2795673bbb9fe43be570439e3b39

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    MLFLOW_DISABLE_AGENT_HINT=1 \
    MODELO_LOCAL=/app/modelo \
    PORT=7860

# libgomp1: biblioteca de paralelismo que usan CatBoost y scikit-learn.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*

# Usuario sin privilegios (UID 1000, el que espera Hugging Face Spaces).
RUN useradd --create-home --uid 1000 servicio
WORKDIR /app

# Primero las dependencias, que cambian poco (con hashes, solo ruedas): así Docker reutiliza esta capa.
COPY requirements-servicio.lock .
RUN pip install --require-hashes --only-binary :all: -r requirements-servicio.lock

# Código, parámetros, contrato y el modelo exportado.
COPY params.yaml contrato_datos.yaml ./
COPY src/ src/
COPY modelo/ modelo/
RUN mkdir -p resultados && chown -R servicio:servicio /app/resultados

USER servicio
EXPOSE 7860
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen(f\"http://127.0.0.1:{os.environ.get('PORT', '7860')}/salud\", timeout=4)"
CMD ["sh", "-c", "exec uvicorn servicio:app --app-dir src --host 0.0.0.0 --port ${PORT:-7860}"]
