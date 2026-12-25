FROM debian:12-slim AS viewer
RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates
RUN curl -fsSLo /three.tgz https://registry.npmjs.org/three/-/three-0.188.0.tgz \
 && echo "19a8af9aa8006a772177925cc37a95d8163a1f05a3909b180c8b86ecc1c534089516aac9263814b5947ec1f08d3487e859bee9146708e67cb0cdf7b2bc26a662  /three.tgz" | sha512sum -c - \
 && mkdir /vendor && cd /tmp && tar xzf /three.tgz \
 && cp package/build/three.module.js package/build/three.core.js package/examples/jsm/controls/OrbitControls.js package/LICENSE /vendor/ \
 && sed -i "s#from 'three'#from './three.module.js'#" /vendor/OrbitControls.js

FROM debian:12-slim AS claude
ARG CLAUDE_CODE=2.1.355
ARG CLAUDE_CODE_SHA256=74c5538dddbdbacc701f55ada9b49f5b28790929678fcefe7e2e0c0331e48eb2
RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates
RUN curl -fsSLo /claude "https://downloads.claude.ai/claude-code-releases/$CLAUDE_CODE/linux-x64/claude" && echo "$CLAUDE_CODE_SHA256  /claude" | sha256sum -c - && chmod 755 /claude

FROM python:3.13-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY *.py first_setup.json ./
COPY static static
COPY --from=viewer /vendor static/vendor
COPY --from=claude /claude /usr/local/bin/claude
RUN useradd --uid 10001 app && mkdir /data && chown app /data
USER app
HEALTHCHECK --interval=30s --start-period=10s CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/health', timeout=3)"]
# One process on purpose: the live feed and running chats are kept in memory.
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8080", "--no-access-log"]
