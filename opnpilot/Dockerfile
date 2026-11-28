FROM python:3.12-slim-bookworm
ENV PYTHONUNBUFFERED=1
RUN pip install --no-cache-dir aiohttp==3.10.11 paho-mqtt==2.1.0
WORKDIR /app
COPY app/ /app/
CMD ["python3", "-u", "/app/main.py"]
