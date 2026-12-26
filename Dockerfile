FROM node:22-alpine AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PRISM_HOST=0.0.0.0 PRISM_DATABASE_URL=sqlite:////data/prism.db
WORKDIR /app
COPY requirements.lock pyproject.toml alembic.ini ./
COPY backend/ backend/
RUN pip install --no-cache-dir -r requirements.lock && pip install --no-cache-dir -e . --no-deps
COPY --from=web /web/dist frontend/dist
RUN useradd --system --create-home prism && mkdir /data && chown prism /data
USER prism
VOLUME /data
EXPOSE 8000
CMD ["python", "-m", "prism", "serve"]
