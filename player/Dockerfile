FROM python:3.12-slim

# ffmpeg repackages .mkv/.avi films into HLS the iPad and Tesla can play
RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
RUN pip install --no-cache-dir flask==3.* requests==2.* gunicorn==23.* pillow==11.* tzdata

COPY *.py ./
COPY static ./static

EXPOSE 8100
# one worker (shared caches + one view of what's playing), many threads for streams
CMD ["gunicorn","-b","0.0.0.0:8100","-w","1","--threads","48","-t","180","--keep-alive","30","proxy:app"]
