docker run -d --name hlssim -p 8081:8081 \
-e TOKEN_HEADER_NAME="HLS-API-Key" \
-e STATIC_TOKEN="YOUR_API_KEY_VALUE" \
-e RELAX_SEGMENT_AUTH=1 \
hlssim