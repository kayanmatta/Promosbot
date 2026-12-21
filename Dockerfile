# Imagem com Python (bot) e Node (worker do WhatsApp via Baileys).
FROM node:20-slim

RUN apt-get update \
 && apt-get install -y --no-install-recommends python3 ca-certificates \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY whatsapp-test/package.json whatsapp-test/package-lock.json whatsapp-test/worker.mjs whatsapp-test/test.mjs whatsapp-test/image.mjs whatsapp-test/session.mjs ./whatsapp-test/
RUN cd whatsapp-test && npm ci --omit=dev --ignore-scripts --no-audit --no-fund

COPY *.py ./
COPY tools/*.py ./tools/
COPY admin/*.py ./admin/
RUN mkdir -p /data /app/whatsapp-test/auth-promo \
 && chown -R node:node /data /app/whatsapp-test/auth-promo

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 DB_PATH=/data/promos.db LOG_FILE=/data/promos.log
VOLUME ["/data", "/app/whatsapp-test/auth-promo"]
USER node
# A sessão do WhatsApp precisa ser pareada ANTES (escaneando o QR). Rode no host:
#   cd whatsapp-test && npm ci && node test.mjs list
# Depois monte auth-promo como volume (ver README).
CMD ["python3", "main.py"]
