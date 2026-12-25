FROM python:3.13-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
COPY pyproject.toml ./
COPY src ./src
COPY certs/russian-trusted.pem /app/certs/russian-trusted.pem
ENV MAI_CA_FILE=/app/certs/russian-trusted.pem
RUN python -m pip install --no-cache-dir '.[postgres]'
USER 10001:10001
CMD ["python", "-m", "factor_analysis.web_report"]
