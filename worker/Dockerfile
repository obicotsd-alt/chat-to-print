FROM ubuntu:24.04 AS studio
ARG STUDIO_URL=https://github.com/bambulab/BambuStudio/releases/download/v02.09.02.65/BambuStudio_ubuntu24.04-v02.09.02.65-20261208142859.AppImage
ARG STUDIO_SHA256=7a94fed5e851157dd6ec18877a7657dd6d6407284c592736d3144555ed5bc04c
RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates
RUN curl -fsSLo /studio.AppImage "$STUDIO_URL" && echo "$STUDIO_SHA256  /studio.AppImage" | sha256sum -c - \
 && chmod +x /studio.AppImage && cd /opt && /studio.AppImage --appimage-extract >/dev/null \
 && mv squashfs-root bambu-studio && chmod -R a+rX bambu-studio

FROM ubuntu:24.04
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PATH=/venv/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
# The graphics libraries are only there because Bambu Studio won't start without them.
RUN apt-get update && apt-get install -y --no-install-recommends python3 python3-venv fonts-dejavu-core \
    libgtk-3-0t64 libwebkit2gtk-4.1-0 libgl1 libegl1 libgstreamer1.0-0 libgstreamer-plugins-base1.0-0 libgstreamer-gl1.0-0 libdw1t64 libatomic1 libsecret-1-0 \
 && rm -rf /var/lib/apt/lists/*
RUN python3 -m venv /venv && /venv/bin/pip install --no-cache-dir build123d==0.15.0 trimesh==5.2.6 numpy==2.5.5 scipy==1.18.1 pillow==13.0.0 \
    networkx==3.7 manifold3d==4.0.0 fast-simplification==0.2.0
COPY --from=studio /opt/bambu-studio /opt/bambu-studio
WORKDIR /srv
COPY *.py ./
RUN useradd --uid 10002 worker
USER worker
HEALTHCHECK --interval=30s --start-period=20s CMD ["python3", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:9000/options', timeout=5)"]
CMD ["python3", "server.py"]
