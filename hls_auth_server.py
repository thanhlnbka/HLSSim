import os
import sys
import threading
import time
from typing import Optional

from hls_streamer import start_http_server  # reuse auth + playlist rewriting


def getenv(name: str, default: str) -> str:
    value = os.environ.get(name)
    return default if value is None or value == "" else value


def main() -> None:
    directory = getenv("HLS_LOW_OUTPUT_DIR", "/app/hls-low")
    port = int(getenv("HLS_LOW_PORT", "8081"))
    os.makedirs(directory, exist_ok=True)

    httpd = start_http_server(directory, port)

    stop: Optional[threading.Event] = threading.Event()
    try:
        while not stop.is_set():
            time.sleep(0.5)
    except KeyboardInterrupt:
        try:
            httpd.shutdown()
        except Exception:
            pass
        sys.exit(0)


if __name__ == "__main__":
    main()


