# 基础镜像
FROM python:3.12-slim

WORKDIR /app

# 安装依赖（利用 Docker 缓存）
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple

# 复制代码
COPY . .

# 目录权限（data/logs 需要可写）
RUN mkdir -p data logs && chmod 777 data logs

# 默认端口
EXPOSE 5000

# 健康检查
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:5000/login')" || exit 1

# 生产模式（waitress）
CMD ["python", "run.py", "prod"]
