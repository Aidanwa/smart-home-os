# Scale service (scale/README.md). Kept out of the uv workspace: its Bluetooth packages would
# otherwise change the shared uv.lock and make every image reinstall its dependencies.
FROM python:3.12-slim
WORKDIR /app

# Exact versions with hashes, compiled for the Pi (aarch64): see scale/README.md to update.
COPY scale/requirements.txt ./
RUN pip install --no-cache-dir --require-hashes -r requirements.txt

COPY scale/scale_service.py ./
ENV PYTHONUNBUFFERED=1
CMD ["python", "scale_service.py"]
