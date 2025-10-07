import os
import signal
import subprocess
import sys
import threading
import time
from http.server import SimpleHTTPRequestHandler
from socketserver import TCPServer
from functools import partial
from urllib.parse import urlparse, parse_qs
import hmac
import hashlib


def getenv(name: str, default: str) -> str:
    value = os.environ.get(name)
    return default if value is None or value == "" else value


STATIC_TOKEN = os.environ.get("STATIC_TOKEN", "")
HMAC_SECRET = os.environ.get("HMAC_SECRET", "")
TOKEN_HEADER_NAME = os.environ.get("TOKEN_HEADER_NAME", "X-Auth-Token")
RELAX_SEGMENT_AUTH = os.environ.get("RELAX_SEGMENT_AUTH", "1") in ("1", "true", "yes")


class CORSRequestHandler(SimpleHTTPRequestHandler):
    # Add minimal CORS to allow players in browsers load HLS
    def end_headers(self):  # type: ignore[override]
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "*")
        super().end_headers()

    def log_message(self, format: str, *args) -> None:  # noqa: A003 - keep signature
        sys.stdout.write("[http] " + (format % args) + "\n")
        sys.stdout.flush()

    def do_OPTIONS(self):  # type: ignore[override]
        self.send_response(204)
        self.end_headers()

    def _is_authorized(self) -> bool:
        # No auth configured
        if not STATIC_TOKEN and not HMAC_SECRET:
            return True

        # Allow status page without token
        if self.path in ("/", "/status", "/healthz"):
            return True

        # Allow .ts segment without auth when relaxed (useful for fake/testing)
        if RELAX_SEGMENT_AUTH and self.path.lower().endswith('.ts'):
            return True

        # Header token
        header_token = self.headers.get(TOKEN_HEADER_NAME)
        if STATIC_TOKEN and header_token and hmac.compare_digest(header_token, STATIC_TOKEN):
            return True

        # Query params
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)

        # Static token via query
        if STATIC_TOKEN:
            tok_list = query.get("token", [])
            if tok_list and hmac.compare_digest(tok_list[0], STATIC_TOKEN):
                return True

        # HMAC mode: sig over (path_without_query + "|" + exp)
        if HMAC_SECRET:
            sig_list = query.get("sig", [])
            exp_list = query.get("exp", [])
            if sig_list and exp_list:
                try:
                    exp = int(exp_list[0])
                except ValueError:
                    return False
                now = int(time.time())
                if exp < now:
                    return False
                message = (parsed.path + "|" + str(exp)).encode("utf-8")
                expected = hmac.new(HMAC_SECRET.encode("utf-8"), message, hashlib.sha256).hexdigest()
                if hmac.compare_digest(expected, sig_list[0]):
                    return True
        return False

    def do_GET(self):  # type: ignore[override]
        if not self._is_authorized():
            self.send_response(403)
            self.end_headers()
            self.wfile.write(b"Forbidden\n")
            return
        # If playlist, rewrite segment URIs to propagate auth
        if self.path.endswith('.m3u8'):
            try:
                fs_path = self.translate_path(self.path)
                with open(fs_path, 'rb') as f:
                    content = f.read().decode('utf-8', errors='replace')
                rewritten = self._rewrite_playlist(content)
                data = rewritten.encode('utf-8')
                self.send_response(200)
                self.send_header('Content-Type', 'application/vnd.apple.mpegurl')
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            except Exception as exc:  # noqa: BLE001 - serve default if failed
                sys.stderr.write(f"playlist rewrite error: {exc}\n")
                sys.stderr.flush()
        super().do_GET()

    def do_HEAD(self):  # type: ignore[override]
        if not self._is_authorized():
            self.send_response(403)
            self.end_headers()
            return
        super().do_HEAD()

    def _rewrite_playlist(self, text: str) -> str:
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)

        # Determine auth propagation mode
        propagate_query = ""
        if STATIC_TOKEN:
            # Use provided token in query if any; otherwise embed static token
            token_val = query.get('token', [None])[0] or STATIC_TOKEN
            propagate_query = f"token={token_val}"
        elif HMAC_SECRET:
            exp = query.get('exp', [None])[0]
            if not exp:
                # Without exp, we cannot sign; return original
                return text
            try:
                int(exp)
            except Exception:
                return text

            def sign_path(u: str) -> str:
                # Keep absolute URLs untouched
                if u.startswith('http://') or u.startswith('https://'):
                    target_path = urlparse(u).path
                else:
                    # Treat as relative path rooted at / (same handler)
                    # Build absolute path for signing
                    base_dir = os.path.dirname(parsed.path) or '/'
                    # Normalize join
                    joined = os.path.normpath(os.path.join(base_dir, u))
                    if not joined.startswith('/'):
                        joined = '/' + joined
                    target_path = joined
                msg = (target_path + '|' + exp).encode('utf-8')
                sig = hmac.new(HMAC_SECRET.encode('utf-8'), msg, hashlib.sha256).hexdigest()
                return append_query(u, f"sig={sig}&exp={exp}")
        else:
            return text

        def append_query(u: str, q: str) -> str:
            if not q:
                return u
            if u.startswith('#'):
                return u
            if '?' in u:
                return u + '&' + q
            return u + '?' + q

        lines = []
        for line in text.splitlines():
            if not line or line.startswith('#'):
                lines.append(line)
                continue
            # URI line
            if HMAC_SECRET and not STATIC_TOKEN:
                try:
                    new_line = sign_path(line)
                except Exception:
                    new_line = line
                lines.append(new_line)
            else:
                lines.append(append_query(line, propagate_query))
        return "\n".join(lines) + ("\n" if text.endswith("\n") else "")


def start_http_server(directory: str, port: int) -> TCPServer:
    handler = partial(CORSRequestHandler, directory=directory)
    httpd = TCPServer(("0.0.0.0", port), handler)

    def serve():
        with httpd:
            sys.stdout.write(f"Serving {directory} on port {port}\n")
            sys.stdout.flush()
            httpd.serve_forever(poll_interval=0.5)

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    return httpd


def build_ffmpeg_command(
    output_dir: str,
    playlist_name: str,
    segment_name: str,
    width: int,
    height: int,
    framerate: int,
    gop_size: int,
    hls_time: int,
    hls_list_size: int,
) -> list[str]:
    # Synthetic video and audio sources that run forever
    video_src = f"testsrc2=size={width}x{height}:rate={framerate}"
    audio_src = "sine=frequency=1000:sample_rate=48000:beep_factor=4"

    segment_pattern = os.path.join(output_dir, f"{segment_name}_%05d.ts")
    playlist_path = os.path.join(output_dir, playlist_name)

    return [
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        getenv("FFMPEG_LOGLEVEL", "error"),
        # inputs
        "-f",
        "lavfi",
        "-i",
        video_src,
        "-f",
        "lavfi",
        "-i",
        audio_src,
        # video encoding
        "-c:v",
        getenv("VIDEO_CODEC", "libx264"),
        "-preset",
        getenv("X264_PRESET", "veryfast"),
        "-tune",
        getenv("X264_TUNE", "zerolatency"),
        "-profile:v",
        getenv("X264_PROFILE", "baseline"),
        "-level",
        getenv("X264_LEVEL", "3.0"),
        "-pix_fmt",
        "yuv420p",
        "-g",
        str(gop_size),
        "-keyint_min",
        str(gop_size),
        "-sc_threshold",
        "0",
        getenv("VIDEO_BITRATE_FLAG", "-b:v"),
        getenv("VIDEO_BITRATE", "1500k"),
        # audio encoding
        "-c:a",
        getenv("AUDIO_CODEC", "aac"),
        "-ar",
        "48000",
        "-ac",
        getenv("AUDIO_CHANNELS", "2"),
        "-b:a",
        getenv("AUDIO_BITRATE", "128k"),
        # hls muxer config
        "-f",
        "hls",
        "-hls_time",
        str(hls_time),
        "-hls_list_size",
        str(hls_list_size),
        "-hls_flags",
        getenv("HLS_FLAGS", "delete_segments+append_list+program_date_time+independent_segments"),
        "-hls_segment_type",
        getenv("HLS_SEGMENT_TYPE", "mpegts"),
        "-hls_segment_filename",
        segment_pattern,
        playlist_path,
    ]


def ensure_dir(path: str) -> None:
    os.makedirs(path, exist_ok=True)


def supervise_ffmpeg(cmd: list[str]) -> None:
    backoff_seconds = 1
    max_backoff = 15
    while True:
        sys.stdout.write("Starting ffmpeg: " + " ".join(cmd) + "\n")
        sys.stdout.flush()
        try:
            proc = subprocess.Popen(cmd)
            # Wait for process to exit or for a termination signal
            while True:
                ret = proc.poll()
                if ret is not None:
                    sys.stdout.write(f"ffmpeg exited with code {ret}\n")
                    sys.stdout.flush()
                    break
                time.sleep(0.5)
            # Exited unexpectedly; backoff and restart
            time.sleep(backoff_seconds)
            backoff_seconds = min(max_backoff, backoff_seconds * 2)
        except KeyboardInterrupt:
            raise
        except Exception as exc:  # noqa: BLE001 - top-level supervisor
            sys.stderr.write(f"ffmpeg supervisor error: {exc}\n")
            sys.stderr.flush()
            time.sleep(backoff_seconds)
            backoff_seconds = min(max_backoff, backoff_seconds * 2)


def main() -> None:
    output_dir = getenv("HLS_OUTPUT_DIR", "/app/hls")
    playlist_name = getenv("HLS_PLAYLIST", "index.m3u8")
    segment_name = getenv("HLS_SEGMENT_PREFIX", "segment")
    port = int(getenv("HLS_PORT", "8080"))

    width = int(getenv("VIDEO_WIDTH", "1280"))
    height = int(getenv("VIDEO_HEIGHT", "720"))
    framerate = int(getenv("FRAMERATE", "30"))
    gop_size = int(getenv("GOP_SIZE", str(framerate * 2)))

    hls_time = int(getenv("HLS_TIME", "2"))
    hls_list_size = int(getenv("HLS_LIST_SIZE", "6"))

    ensure_dir(output_dir)

    # Pre-create an empty placeholder playlist to avoid 404 before ffmpeg writes
    playlist_path = os.path.join(output_dir, playlist_name)
    if not os.path.exists(playlist_path):
        with open(playlist_path, "w", encoding="utf-8") as f:
            f.write("#EXTM3U\n#EXT-X-VERSION:3\n# Waiting for encoder...\n")

    httpd = start_http_server(output_dir, port)

    cmd = build_ffmpeg_command(
        output_dir=output_dir,
        playlist_name=playlist_name,
        segment_name=segment_name,
        width=width,
        height=height,
        framerate=framerate,
        gop_size=gop_size,
        hls_time=hls_time,
        hls_list_size=hls_list_size,
    )

    stop_event = threading.Event()

    def handle_signal(signum, frame):  # noqa: ANN001 - signal handler signature
        sys.stdout.write(f"Received signal {signum}, shutting down...\n")
        sys.stdout.flush()
        stop_event.set()
        try:
            httpd.shutdown()
        except Exception:
            pass

    signal.signal(signal.SIGINT, handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)

    supervisor_thread = threading.Thread(target=supervise_ffmpeg, args=(cmd,), daemon=True)
    supervisor_thread.start()

    try:
        while not stop_event.is_set():
            time.sleep(0.5)
    except KeyboardInterrupt:
        handle_signal(signal.SIGINT, None)  # type: ignore[arg-type]


if __name__ == "__main__":
    main()


