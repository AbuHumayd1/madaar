FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 TMPDIR=/tmp
WORKDIR /app
RUN useradd --create-home --uid 10001 capacity
# Build only from the five-file allowlisted context described in the runner guide.
COPY quick_exam_capacity.py benchmark_grants.py railway_runner.py /app/benchmarks/
USER 10001
CMD ["python", "-m", "benchmarks.railway_runner"]
