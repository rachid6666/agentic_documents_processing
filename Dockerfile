FROM python:3.13-slim
WORKDIR /app
COPY requirements.lock requirements-local.lock ./
RUN pip install --extra-index-url https://download.pytorch.org/whl/cpu --no-cache-dir --require-hashes -r requirements-local.lock
COPY . .
ENV PYTHONPATH=/app/src
CMD ["uvicorn", "agentic_doc_correction.api:app", "--host", "0.0.0.0", "--port", "8000"]
