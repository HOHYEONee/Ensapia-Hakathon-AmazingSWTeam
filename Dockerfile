# Livly trade helper web service (Q3/Q6). No API key or external LLM is needed at runtime.
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PORT=7860
WORKDIR /app
COPY contracts/requirements.txt contracts/requirements.txt
COPY backend/requirements.txt backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt
COPY contracts contracts
COPY dataset/items.json dataset/schema.json dataset/
COPY agents/domain_knowledge.json agents/personas.json agents/
COPY backend backend
COPY frontend frontend
EXPOSE 7860
CMD ["sh", "-c", "python -m uvicorn backend.app:app --host 0.0.0.0 --port ${PORT}"]
