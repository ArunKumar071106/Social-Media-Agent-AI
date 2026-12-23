FROM python:3.13-slim
WORKDIR /srv
COPY pyproject.toml uv.lock ./
RUN pip install --no-cache-dir uv && uv sync --frozen --no-dev --no-cache
COPY . .
ENV PATH="/srv/.venv/bin:$PATH" PYTHONUNBUFFERED=1
RUN useradd --system smm
USER smm
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
