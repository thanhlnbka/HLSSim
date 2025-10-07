import os
from datetime import datetime, timedelta, timezone

import av
import click

@click.command()
@click.option("--apikey", type=str, required=True, envvar="HLSSIM_API_KEY", default="YOUR_API_KEY_VALUE", help="API key")

def streaming(apikey: str) -> None:
    container = av.open(
        "http://localhost:8081/index.m3u8",
        options={
            "headers": f"HLS-API-Key: {apikey}\r\n",
            "max_reload": "2",
            "rw_timeout": "8000000",
        },
    )
    video_stream = container.streams.video[0]

    JST = timezone(timedelta(hours=9), "JST")

    def _open_output():
        jst_now = datetime.now(JST).strftime("%Y%m%d%H%M%S")
        file = os.path.dirname(__file__) + f"/{jst_now}.mp4"
        _output = av.open(file, "w")
        # Create an output stream with the same codec as input and copy key params
        codec_name = getattr(video_stream.codec_context, "name", None) or getattr(video_stream.codec, "name", None) or "h264"
        _output_stream = _output.add_stream(codec_name)
        try:
            _output_stream.codec_context.extradata = video_stream.codec_context.extradata
        except Exception:
            pass
        try:
            _output_stream.codec_context.width = video_stream.codec_context.width
            _output_stream.codec_context.height = video_stream.codec_context.height
        except Exception:
            pass
        try:
            _output_stream.codec_context.time_base = video_stream.time_base
        except Exception:
            pass
        return _output, _output_stream

    output, output_stream = _open_output()
    start_dts = 0
    start_pts = 0

    for packet in container.demux(video_stream):
        if packet.dts is None:
            continue

        output_time_sec = (packet.pts - start_pts) * packet.time_base
        if 10 <= output_time_sec and packet.is_keyframe:
            output.close()
            output, output_stream = _open_output()
            start_dts = packet.dts
            start_pts = packet.pts

        packet.dts -= start_dts
        packet.pts -= start_pts
        packet.stream = output_stream
        output.mux(packet)


if __name__ == "__main__":
    streaming()