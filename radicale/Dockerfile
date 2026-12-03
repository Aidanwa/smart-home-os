# Radicale, the CalDAV server behind the hub calendar (docs/calendar.md, radicale/README.md).
# Kept out of the uv workspace like scale/: its packages are pinned with hashes in requirements.txt.
FROM python:3.12-alpine

COPY radicale/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir --require-hashes -r /tmp/requirements.txt \
    && rm /tmp/requirements.txt \
    && apk add --no-cache su-exec \
    && adduser -D -H -u 5232 radicale

COPY radicale/config /etc/radicale/config
COPY radicale/entrypoint.sh /entrypoint.sh

ENV PYTHONUNBUFFERED=1
EXPOSE 5232
ENTRYPOINT ["/bin/sh", "/entrypoint.sh"]
