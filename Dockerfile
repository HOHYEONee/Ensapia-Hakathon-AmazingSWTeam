# Actual frozen ML demo. No API key or external LLM is needed at runtime.
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PORT=7860 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
WORKDIR /app
COPY contracts/requirements.txt contracts/requirements.txt
COPY backend/requirements.txt backend/requirements.txt
COPY ml/requirements-runtime.txt ml/requirements-runtime.txt
RUN pip install --no-cache-dir -r backend/requirements.txt -r ml/requirements-runtime.txt
COPY contracts contracts
COPY dataset/items.json dataset/schema.json dataset/
COPY agents/domain_knowledge.json agents/personas.json agents/
COPY backend backend
COPY ml ml
COPY models models
COPY frontend frontend
EXPOSE 7860
CMD ["sh", "-c", "python -m uvicorn backend.release:app --host 0.0.0.0 --port ${PORT} --workers 1"]
