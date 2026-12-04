FROM python:3.13.18-slim-bookworm@sha256:f0fa218d5b06f9b9235024fa061cde2cb141f726de52134471053d2d9b5324a3

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONTZPATH="" \
    FITNESSLOG_DB=/data/fitness.sqlite3 \
    FITNESSLOG_PASSWORD_FILE=/data/owner-password

# Pass the release timestamp to account creation and Python's bytecode compiler.
ARG SOURCE_DATE_EPOCH
RUN groupadd --gid 10001 fitnesslog \
    && useradd --uid 10001 --gid fitnesslog --no-create-home --shell /usr/sbin/nologin fitnesslog \
    && install -d -o fitnesslog -g fitnesslog -m 0700 /data

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir --require-hashes --only-binary=:all: -r requirements.txt
COPY LICENSE .
COPY docs/catalog/ /usr/share/licenses/fitness-log/catalog/
COPY app/ .
# Keep the root-owned application readable even from a private checkout.
RUN chmod -R u=rwX,go=rX /app /usr/share/licenses/fitness-log

USER 10001:10001
EXPOSE 8080

CMD ["gunicorn", "--bind", "0.0.0.0:8080", "--worker-class", "gthread", "--workers", "1", "--threads", "4", "--timeout", "30", "--graceful-timeout", "20", "--worker-tmp-dir", "/tmp", "--no-control-socket", "portable:application"]
