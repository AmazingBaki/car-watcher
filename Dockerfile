FROM python:3.11-slim

WORKDIR /app
COPY car_watcher.py bot.py ./

ENV PYTHONUNBUFFERED=1
ENV SKIP_LALAFO=1
CMD ["python", "bot.py"]
