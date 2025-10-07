FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# Install ffmpeg and minimal runtime deps
RUN apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        ffmpeg \
        ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# No extra Python deps required; copy only the scripts
COPY hls_streamer.py /app/hls_streamer.py
COPY hls_auth_server.py /app/hls_auth_server.py
COPY low_hls.sh /app/low_hls.sh
RUN chmod +x /app/low_hls.sh

# Default configuration via env
ENV HLS_OUTPUT_DIR=/app/hls \
    HLS_PLAYLIST=index.m3u8 \
    HLS_SEGMENT_PREFIX=segment \
    HLS_PORT=8080 \
    VIDEO_WIDTH=1280 \
    VIDEO_HEIGHT=720 \
    FRAMERATE=30 \
    GOP_SIZE=60 \
    HLS_TIME=2 \
    HLS_LIST_SIZE=6 \
    FFMPEG_LOGLEVEL=error \
    # Token options (optional)
    STATIC_TOKEN= \
    HMAC_SECRET= \
    TOKEN_HEADER_NAME=X-Auth-Token
EXPOSE 8080 8081

# Default to low-resource streamer; override to Python with: docker run ... hlssim python /app/hls_full_streamer.py
CMD ["/app/low_hls.sh"]


