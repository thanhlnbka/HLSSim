## HLSSim - Fake HLS Generator

Generate a fake HLS stream (runs indefinitely) for testing players, pipelines, or backend integrations.

There are 2 operation modes:
- Low-resource (stream copy) - DEFAULT: loops a short pre-encoded MP4 and segments it with `-c copy` to minimize CPU usage. Served via a token-aware HTTP server.
- Full (Python + ffmpeg): generates synthetic video/audio via ffmpeg and serves over an embedded HTTP server. More resource intensive.

### 1) Build the Docker image
```bash
docker build -t hlssim .
```

### 2) Run the low-resource mode (DEFAULT)
Runs the `/app/low_hls.sh` script and listens on port 8081.
```bash
docker rm -f hlssim >/dev/null 2>&1 || true
docker run -d --name hlssim -p 8081:8081 hlssim
```

Open the playback URL:
```
http://localhost:8081/index.m3u8
```

### 3) Run the full Python streamer
Override the container command to run the Python streamer on port 8080:
```bash
docker rm -f hlssim >/dev/null 2>&1 || true
docker run -d --name hlssim -p 8080:8080 hlssim python /app/hls_streamer.py
```

Open the playback URL:
```
http://localhost:8080/index.m3u8
```

### 4) Configure quality/FFmpeg via environment variables
Common variables (apply to both modes):
```bash
# Video
-e VIDEO_WIDTH=1280 -e VIDEO_HEIGHT=720 -e FRAMERATE=30 -e GOP_SIZE=60 \
-e VIDEO_CODEC=libx264 -e VIDEO_BITRATE=1500k
# Audio
-e AUDIO_CODEC=aac -e AUDIO_CHANNELS=2 -e AUDIO_BITRATE=128k
# HLS
-e HLS_OUTPUT_DIR=/app/hls -e HLS_PLAYLIST=index.m3u8 -e HLS_SEGMENT_PREFIX=segment \
-e HLS_TIME=2 -e HLS_LIST_SIZE=6 -e HLS_FLAGS=delete_segments+append_list+program_date_time+independent_segments
# Logging
-e FFMPEG_LOGLEVEL=error
```

Suggestion for low-resource mode (keep CPU low):
```bash
-e VIDEO_WIDTH=640 -e VIDEO_HEIGHT=360 -e FRAMERATE=24 -e VIDEO_BITRATE=400k
```

### 5) Token-based protection (optional)
There are two ways to protect HLS access:

- Static token: set `STATIC_TOKEN` and use either an HTTP header or query param.
  - Header: `X-Auth-Token: <token>` (header name can be changed with `TOKEN_HEADER_NAME`)
  - Query: `?token=<token>`

- HMAC-signed URLs: set `HMAC_SECRET` and sign `sig` and `exp` parameters.
  - The signed message is `"<path>|<exp>"` (e.g., `"/index.m3u8|1699999999"`).
  - `sig` is hex HMAC-SHA256, `exp` is an expiration Unix epoch.

Example with static token (low-resource on 8081):
```bash
docker rm -f hlssim >/dev/null 2>&1 || true
docker run -d --name hlssim -p 8081:8081 -e STATIC_TOKEN=secret hlssim

# 403 without token
curl -s -o /dev/null -w "%{http_code}\n" http://localhost:8081/index.m3u8
# 200 with header
curl -s -o /dev/null -w "%{http_code}\n" -H "X-Auth-Token: secret" http://localhost:8081/index.m3u8
# 200 with query
curl -s -o /dev/null -w "%{http_code}\n" "http://localhost:8081/index.m3u8?token=secret"
```

Example with HMAC-signed URL (low-resource on 8081):
```bash
docker rm -f hlssim >/dev/null 2>&1 || true
docker run -d --name hlssim -p 8081:8081 -e HMAC_SECRET=mysecret hlssim

EXP=$(($(date +%s)+300))
SIG=$(HMAC=mysecret EXP=$EXP python3 - <<'PY'
import hmac,hashlib,os,sys
secret=os.environ['HMAC'].encode()
exp=os.environ['EXP']
path='/index.m3u8'
msg=(path+'|'+exp).encode()
sys.stdout.write(hmac.new(secret,msg,hashlib.sha256).hexdigest())
PY
)

# 200: with signature
curl -s -o /dev/null -w "%{http_code}\n" "http://localhost:8081/index.m3u8?sig=$SIG&exp=$EXP"
# 403: missing signature
curl -s -o /dev/null -w "%{http_code}\n" http://localhost:8081/index.m3u8
# 403: expired signature
EXPOLD=$(($(date +%s)-10))
SIGOLD=$(HMAC=mysecret EXP=$EXPOLD python3 - <<'PY'
import hmac,hashlib,os,sys
secret=os.environ['HMAC'].encode()
exp=os.environ['EXP']
path='/index.m3u8'
msg=(path+'|'+exp).encode()
sys.stdout.write(hmac.new(secret,msg,hashlib.sha256).hexdigest())
PY
)
curl -s -o /dev/null -w "%{http_code}\n" "http://localhost:8081/index.m3u8?sig=$SIGOLD&exp=$EXPOLD"
```

Note: When signing URLs for `.ts` segments, ensure you sign the correct `path` (e.g., `/segment_00001.ts`).

### 6) Default endpoints
- Low-resource streamer (default): `http://localhost:8081/index.m3u8`
- Python streamer: `http://localhost:8080/index.m3u8`

### 7) Quick debugging
- View container logs: `docker logs -f hlssim`
- Check playlist: `curl http://localhost:8080/index.m3u8` or `curl http://localhost:8081/index.m3u8`
- Change ffmpeg log level: `-e FFMPEG_LOGLEVEL=info`

