# AutoApply web version: the app, and Chrome on a virtual screen (for reading company websites).
FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    DISPLAY=:99 \
    JOBBOT_SERVER=1 \
    JOBBOT_STORAGE=/data \
    HOST=0.0.0.0 \
    PORT=8000 \
    TZ=Asia/Kolkata
# TZ is the clock for logs, "applied today" and the daily run times; set TZ=... in .env to change it.

RUN apt-get update \
 && apt-get install -y --no-install-recommends xvfb tini curl tzdata libatomic1 fonts-liberation fonts-noto-color-emoji \
 && rm -rf /var/lib/apt/lists/*

# Newer OpenSSL (3.5+) starts each secure connection with a post-quantum key exchange whose larger first message
# never got an answer from the server's network (pip, Gemini and Gmail all timed out in the handshake). The classic
# exchanges below are what every site accepts.
RUN printf 'openssl_conf = init\n[init]\nssl_conf = ssl_sect\n[ssl_sect]\nsystem_default = sys\n[sys]\nGroups = X25519:secp256r1:secp384r1\n' \
      > /etc/ssl/jobbot-openssl.cnf
ENV OPENSSL_CONF=/etc/ssl/jobbot-openssl.cnf

WORKDIR /app
COPY backend/requirements.txt backend/constraints.txt backend/
RUN pip install --retries 10 --timeout 60 -r backend/requirements.txt -c backend/constraints.txt \
 && python -m playwright install --with-deps chromium \
 && (python -m playwright install --with-deps chrome || echo "Google Chrome not available on this CPU; using Chromium")

COPY . .
RUN chmod +x deploy/entrypoint.sh

EXPOSE 8000
VOLUME ["/data"]
HEALTHCHECK --interval=60s --timeout=5s --start-period=40s CMD curl -fs http://127.0.0.1:8000/ > /dev/null || exit 1
ENTRYPOINT ["tini", "--", "/app/deploy/entrypoint.sh"]
