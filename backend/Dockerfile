FROM python:3.12-slim

# Unbuffered stdout so container logs appear in real time.
ENV PYTHONUNBUFFERED=1

WORKDIR /app

# Install dependencies first so this layer is cached across code changes.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY tests ./tests
# Root conftest.py puts /app on sys.path so plain `pytest` works in-container.
COPY conftest.py .

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
