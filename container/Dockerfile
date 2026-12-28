# The shared browser: Google Chrome, CJK fonts and the agent-browser CLI. Runs with --network none (see run.py).
# Chrome comes from Google because Debian's Chromium can lag several releases behind on security fixes.
# Rebuild with `python3 install.py install --rebuild` regularly: nothing updates Chrome inside the image.
FROM debian:trixie-slim
RUN apt-get update \
 && apt-get install -y --no-install-recommends nodejs fonts-noto-cjk fonts-noto-color-emoji ca-certificates curl \
 && curl -fsSL -o /etc/apt/keyrings/google.asc https://dl.google.com/linux/linux_signing_key.pub \
 && echo 'deb [signed-by=/etc/apt/keyrings/google.asc] https://dl.google.com/linux/chrome/deb/ stable main' > /etc/apt/sources.list.d/google-chrome.list \
 && apt-get update \
 && apt-get install -y --no-install-recommends google-chrome-stable \
 && rm -rf /var/lib/apt/lists/*
ARG AGENT_BROWSER=0.45.1
RUN set -eu; \
    case "$(dpkg --print-architecture)" in \
      amd64) file=agent-browser-linux-x64;   sha=02a8212b11c45807eea77cee4dd3cd394f5b7574106d3b7f9d289fc23b934603 ;; \
      arm64) file=agent-browser-linux-arm64; sha=dfb777dc8730ed24ddbb9f832265307d3027c302660a04bd6c83f60fc7dc78c3 ;; \
      *) echo "unsupported architecture" >&2; exit 1 ;; \
    esac; \
    curl -fsSL -o /usr/local/bin/agent-browser "https://github.com/vercel-labs/agent-browser/releases/download/v$AGENT_BROWSER/$file"; \
    echo "$sha  /usr/local/bin/agent-browser" | sha256sum -c --quiet; \
    chmod 755 /usr/local/bin/agent-browser
COPY container.mjs /opt/browser/container.mjs
CMD ["node", "/opt/browser/container.mjs"]
