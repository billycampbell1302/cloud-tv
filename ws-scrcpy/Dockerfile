FROM node:18-bookworm

RUN apt-get update \
 && apt-get install -y --no-install-recommends adb git ca-certificates \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
# Build ws-scrcpy from source (prebuilt scrcpy-server binary ships in the repo)
RUN git clone --depth 1 https://github.com/NetrisTV/ws-scrcpy.git . \
 && npm install \
 && npm run dist

COPY entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

EXPOSE 8000
ENTRYPOINT ["/entrypoint.sh"]
