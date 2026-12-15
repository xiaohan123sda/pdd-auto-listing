"""
纯 WSGI 入口 —— gunicorn / uwsgi / Docker 用

用法示例:
  gunicorn -w 4 -b 0.0.0.0:5000 wsgi:app
  uwsgi --http 0.0.0.0:5000 --module wsgi:app
"""
from dotenv import load_dotenv
load_dotenv()

from app import create_app
app = create_app()
