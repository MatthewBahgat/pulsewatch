FROM node:22-bookworm-slim
ENV PUPPETEER_SKIP_DOWNLOAD=true CHROME_PATH=/usr/bin/chromium
RUN apt-get update && apt-get install -y --no-install-recommends chromium ca-certificates fonts-liberation && rm -rf /var/lib/apt/lists/*
WORKDIR /runner
RUN npm init -y && npm install --omit=dev --save-exact lighthouse@13.6.0
COPY server.mjs .
USER node
EXPOSE 8080
CMD ["node", "server.mjs"]
