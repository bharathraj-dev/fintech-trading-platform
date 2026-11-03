FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app:/app/generated
WORKDIR /app

COPY services/portfolio-service/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir --disable-pip-version-check -r /app/requirements.txt

COPY database /app/database
COPY services/common /app/common
COPY services/portfolio-service/app /app/app
COPY services/portfolio-service/tests /app/tests
COPY proto /proto
RUN mkdir -p /app/generated && python -m grpc_tools.protoc \
    -I/proto \
    --python_out=/app/generated \
    --grpc_python_out=/app/generated \
    /proto/market.proto /proto/matching.proto /proto/portfolio.proto

RUN useradd --create-home --uid 10001 appuser && chown -R appuser:appuser /app
USER appuser

EXPOSE 50054 9100
CMD ["python", "-m", "app.main"]
