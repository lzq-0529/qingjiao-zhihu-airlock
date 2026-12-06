FROM node:20-slim AS frontend-build
WORKDIR /src/frontend
COPY frontend/package*.json ./
RUN npm ci
COPY i18n /src/i18n
COPY frontend ./
RUN npm run build

FROM python:3.11-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    SZZZ_HACKATHON_OPEN_DEMO=1 \
    SZZZ_DATA_DIR=/data

WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends \
    libreoffice-writer libreoffice-impress libreoffice-calc \
    fonts-noto-cjk libgl1 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

COPY backend/requirements.txt /app/backend/requirements.txt
RUN pip install --no-cache-dir -r /app/backend/requirements.txt

COPY backend /app/backend
COPY --from=frontend-build /src/frontend/dist /app/frontend/dist

VOLUME ["/data"]
EXPOSE 8768
WORKDIR /app/backend
CMD ["uvicorn", "app.api.web:create_app", "--factory", "--host", "0.0.0.0", "--port", "8768"]
