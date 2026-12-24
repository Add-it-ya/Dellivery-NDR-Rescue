FROM python:3.13-slim
WORKDIR /srv

# Packages first, so that a code change does not install them again.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app

# The app writes nothing to disk, so it does not need to run as root.
USER nobody

# One process only: the call counter and the worker live in its memory. The host sets PORT.
CMD exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}
