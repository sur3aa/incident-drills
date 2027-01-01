FROM python:3.12-slim
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY shop shop
USER nobody
ENV PYTHONUNBUFFERED=1
