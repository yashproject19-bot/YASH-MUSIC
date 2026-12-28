FROM python:3.11-slim
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg git gcc libc6-dev && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY . /app/
RUN pip install --no-cache-dir -r requirements.txt
RUN python -m compileall -q ShrutixMusic yash_provider.py && python -m unittest discover -s tests -v
ENV DISABLE_UPSTREAM_SYNC=1 PERSIST_SESSION=0 PYTHONUNBUFFERED=1
CMD ["python", "-m", "ShrutixMusic"]
