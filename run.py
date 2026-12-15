"""
Flask 应用工厂 —— 开发和生产环境都用这个入口

用法:
  开发（debug模式）:  python run.py dev
  生产（waitress）:  python run.py prod
  纯 WSGI 入口:      from wsgi import app   （gunicorn/uwsgi/Docker 用）
"""
import os
import sys
from pathlib import Path

# 加载 .env 文件（如果存在）
from dotenv import load_dotenv
load_dotenv()

from app import create_app, init_db
from utils.logger import log


def run_dev():
    """开发模式 —— Flask 内置服务器，有热重载"""
    os.environ.setdefault("FLASK_DEBUG", "true")
    os.environ.setdefault("FLASK_ENV", "development")

    app = create_app()
    host = os.getenv("FLASK_HOST", "0.0.0.0")
    port = int(os.getenv("FLASK_PORT", "5000"))
    log.info(f"[DEV] Flask dev server 启动 → http://{host}:{port}")
    app.run(host=host, port=port, debug=True, use_reloader=True)


def run_prod():
    """生产模式 —— waitress WSGI 服务器（Windows友好）"""
    from waitress import serve

    os.environ.setdefault("FLASK_DEBUG", "false")
    os.environ.setdefault("FLASK_ENV", "production")

    app = create_app()
    host = os.getenv("FLASK_HOST", "0.0.0.0")
    port = int(os.getenv("FLASK_PORT", "5000"))
    threads = int(os.getenv("WAITRESS_THREADS", "8"))

    log.info("=" * 60)
    log.info(f"[PROD] 生产模式启动  waitress  {host}:{port}  threads={threads}")
    log.info(f"[PROD] PID={os.getpid()}")
    log.info("=" * 60)

    # waitress 直接 serve（它自己管信号）
    serve(app, host=host, port=port, threads=threads, _quiet=False)


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "dev"
    if mode == "prod":
        run_prod()
    else:
        run_dev()
