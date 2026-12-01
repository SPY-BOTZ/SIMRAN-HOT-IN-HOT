# Multi-stage Dockerfile for single-service Koyeb deployment
# Build from repository root: docker build -f telegram-movie-bot/Dockerfile -t spy-movie-botz .

FROM node:20-alpine AS frontend-builder
WORKDIR /app
COPY package.json package-lock.json* ./
RUN npm install --legacy-peer-deps
COPY index.html tsconfig.json vite.config.ts metadata.json ./
COPY src ./src
RUN npm run build

FROM python:3.11-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8080

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    && rm -rf /var/lib/apt/lists/*

COPY telegram-movie-bot/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY telegram-movie-bot/ ./
COPY --from=frontend-builder /app/dist ./dist

EXPOSE 8080
CMD ["python", "main.py"]
