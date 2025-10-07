#!/usr/bin/env bash
set -euo pipefail

HLS_DIR=${HLS_LOW_OUTPUT_DIR:-/app/hls-low}
ASSET_DIR=${ASSET_DIR:-/app/assets}
PLAYLIST=${HLS_LOW_PLAYLIST:-index.m3u8}
SEG_PREFIX=${HLS_LOW_SEGMENT_PREFIX:-low}
PORT=${HLS_LOW_PORT:-8081}

mkdir -p "$HLS_DIR" "$ASSET_DIR"

# Create a tiny sample MP4 once, then loop it with stream copy (very low CPU)
SAMPLE="$ASSET_DIR/sample.mp4"
if [ ! -f "$SAMPLE" ]; then
  ffmpeg -hide_banner -loglevel error \
    -f lavfi -t 3 -i testsrc2=size=${VIDEO_WIDTH:-640}x${VIDEO_HEIGHT:-360}:rate=${FRAMERATE:-24} \
    -f lavfi -t 3 -i anullsrc=r=48000:cl=stereo \
    -shortest \
    -c:v ${VIDEO_CODEC:-libx264} -preset ${X264_PRESET:-veryfast} -tune ${X264_TUNE:-zerolatency} -profile:v ${X264_PROFILE:-baseline} -level ${X264_LEVEL:-3.0} -pix_fmt yuv420p \
    -b:v ${VIDEO_BITRATE:-400k} -g ${GOP_SIZE:-48} -keyint_min ${GOP_SIZE:-48} -sc_threshold 0 \
    -c:a ${AUDIO_CODEC:-aac} -b:a ${AUDIO_BITRATE:-64k} -ar 48000 -ac ${AUDIO_CHANNELS:-2} \
    "$SAMPLE"
fi

# Start token-aware HTTP server to serve the HLS directory (renamed)
HLS_LOW_OUTPUT_DIR="$HLS_DIR" HLS_LOW_PORT="$PORT" python /app/hls_auth_server.py >/dev/stdout 2>&1 &

SEG_PATTERN="$HLS_DIR/${SEG_PREFIX}_%05d.ts"

exec ffmpeg -hide_banner -loglevel ${FFMPEG_LOGLEVEL:-error} \
  -stream_loop -1 -re -i "$SAMPLE" \
  -c copy \
  -f hls -hls_time ${HLS_TIME:-2} -hls_list_size ${HLS_LIST_SIZE:-6} \
  -hls_flags ${HLS_FLAGS:-delete_segments+append_list+independent_segments} \
  -hls_segment_type ${HLS_SEGMENT_TYPE:-mpegts} \
  -hls_segment_filename "$SEG_PATTERN" \
  "$HLS_DIR/$PLAYLIST"


