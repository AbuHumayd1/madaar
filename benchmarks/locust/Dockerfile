FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY benchmarks/locust/requirements.txt /app/load-requirements.txt
RUN pip install --no-cache-dir -r /app/load-requirements.txt && useradd --uid 10001 --create-home load
COPY benchmarks/quick_exam_capacity.py benchmarks/benchmark_grants.py benchmarks/railway_runner.py /app/benchmarks/
COPY benchmarks/locust/__init__.py benchmarks/locust/scenario.py benchmarks/locust/locustfile.py /app/benchmarks/locust/
USER 10001
# Must be supplied explicitly at deployment; image never auto-arms a test.
CMD ["python", "-m", "locust", "--help"]
