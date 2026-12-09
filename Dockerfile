FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 TZ=Asia/Kolkata KITEALGO_HOME=/data
RUN apt-get update && apt-get install -y --no-install-recommends tzdata && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY pyproject.toml README.md ./
COPY kitealgo ./kitealgo
RUN pip install --no-cache-dir .
WORKDIR /data
CMD ["kitealgo", "start"]
