FROM python:3.13-slim
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app app
COPY knowledge knowledge
RUN useradd --create-home web && mkdir .cache && chown web .cache
USER web
ENV PORT=8000
# One process: the rate limiter and the sentiment job live in memory.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port $PORT --proxy-headers --forwarded-allow-ips='*' --no-access-log"]
