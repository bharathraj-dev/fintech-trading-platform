FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app:/app/generated
WORKDIR /app

COPY services/market-service/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir --disable-pip-version-check -r /app/requirements.txt

COPY database /app/database
COPY services/common /app/common
COPY services/market-service/app /app/app
COPY services/market-service/tests /app/tests
COPY simulator /app/simulator
COPY proto /proto
RUN mkdir -p /app/generated && python -m grpc_tools.protoc \
    -I/proto \
    --python_out=/app/generated \
    --grpc_python_out=/app/generated \
    /proto/market.proto /proto/matching.proto

RUN useradd --create-home --uid 10001 appuser && chown -R appuser:appuser /app
USER appuser

EXPOSE 8000 50052
CMD ["python", "-m", "app.main"]
