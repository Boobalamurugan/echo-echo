# Build on the oldest target (Ubuntu 22.04 amd64) so frozen binaries cannot
# acquire a newer glibc requirement. Record the image digest in CI.
FROM ubuntu:22.04
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    ca-certificates curl build-essential pkg-config python3-dev \
    libportaudio2 libasound2 libpulse0 libglib2.0-0 libdbus-1-3 libnss3 libnspr4 \
    libx11-6 libx11-xcb1 libxcb1 libxcb-shape0 libxcb-cursor0 libxcb-icccm4 libxcb-image0 \
    libxcb-keysyms1 libxcb-render-util0 libxcb-xinerama0 libxcb-xkb1 \
    libxkbcommon0 libxkbcommon-x11-0 libxcomposite1 libxdamage1 libxfixes3 \
    libxrandr2 libxtst6 libxi6 libdrm2 libgbm1 libgl1 libegl1 libfontconfig1 \
    libfreetype6 libcups2 libpango-1.0-0 libcairo2 xz-utils git \
    && rm -rf /var/lib/apt/lists/*
# Build as an ordinary user so Qt WebEngine sandbox stays enabled.
RUN useradd --create-home --uid 1001 builder
USER builder
ENV PATH="/home/builder/.local/bin:${PATH}"
RUN curl -LsSf https://astral.sh/uv/0.9.5/install.sh | sh \
    && chmod o+rx /home/builder /home/builder/.local /home/builder/.local/bin
WORKDIR /workspace
CMD ["bash", "scripts/build-linux.sh"]
