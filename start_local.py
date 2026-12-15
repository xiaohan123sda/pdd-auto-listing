"""start_local.py —— 用本地 SQLite + waitress 快速启动"""
import os, sys
os.environ.pop("DATABASE_URL", None)  # 清掉 Neon URL
os.environ["FLASK_DEBUG"] = "false"
os.environ["FLASK_ENV"] = "production"

from dotenv import load_dotenv
load_dotenv(".env.local", override=True)

from pathlib import Path
Path(__file__).parent.joinpath("data").mkdir(exist_ok=True)

from run import run_prod
run_prod()
