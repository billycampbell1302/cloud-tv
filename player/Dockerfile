FROM python:3.12-slim

WORKDIR /app
RUN pip install --no-cache-dir flask==3.* requests==2.* gunicorn==23.*

COPY proxy.py .
COPY static ./static

EXPOSE 8100
# gevent-style threads so segment streaming doesn't block the channel API.
CMD ["gunicorn","-b","0.0.0.0:8100","-w","2","--threads","16","-t","120","--keep-alive","30","proxy:app"]
