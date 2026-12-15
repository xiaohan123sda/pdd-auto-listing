"""
真实拼多多开放平台完整配置

部署前必须设置的环境变量：
  PDD_CLIENT_ID      — 开放平台应用的 client_id
  PDD_CLIENT_SECRET  — 开放平台应用的 client_secret
  PDD_ACCESS_TOKEN   — 店铺授权令牌（可选，首次可通过OAuth授权获得）

获取方式: https://open.pinduoduo.com → 创建应用 → 配置回调地址 → 店铺授权

Windows PowerShell 设置示例（仅当前会话有效）:
  $env:PDD_CLIENT_ID="your_id"
  $env:PDD_CLIENT_SECRET="your_secret"
  $env:PDD_ACCESS_TOKEN="your_token"

或写入 .env 文件后用 python-dotenv 加载（按需自行安装）。
"""
import os
from pathlib import Path

BASE_DIR = Path(__file__).parent.resolve()
DATA_DIR = BASE_DIR / "data"
LOG_DIR = BASE_DIR / "logs"
DATA_DIR.mkdir(exist_ok=True)
LOG_DIR.mkdir(exist_ok=True)

DB_PATH = DATA_DIR / "pdd_agent.db"

# ============ 数据库 ============
# 优先级：DATABASE_URL 环境变量 > SQLite 本地文件
# Neon Postgres 示例：
#   $env:DATABASE_URL="postgresql://user:pass@ep-xxx.neon.tech/dbname?sslmode=require"
# 留空则自动用本地 SQLite
_DATABASE_URL_ENV = os.getenv("DATABASE_URL", "")
if _DATABASE_URL_ENV:
    DATABASE_URL = _DATABASE_URL_ENV
    # Neon/Render 的 Postgres URL 有时用 postgres:// 开头，SQLAlchemy 2.0 要 postgresql://
    if DATABASE_URL.startswith("postgres://"):
        DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql://", 1)
else:
    DATABASE_URL = f"sqlite:///{DB_PATH}"

# SQLAlchemy 连接参数
SQLALCHEMY_ENGINE_OPTIONS = {
    # SQLite 不支持 pool_pre_ping，Postgres 需要
}
if DATABASE_URL.startswith("postgresql"):
    SQLALCHEMY_ENGINE_OPTIONS = {
        "pool_pre_ping": True,
        "pool_size": 5,
        "max_overflow": 10,
    }

# ============ 拼多多开放平台 ============
PDD_CLIENT_ID = os.getenv("PDD_CLIENT_ID", "")
PDD_CLIENT_SECRET = os.getenv("PDD_CLIENT_SECRET", "")
PDD_ACCESS_TOKEN = os.getenv("PDD_ACCESS_TOKEN", "")

# API 基础地址
PDD_API_BASE = "https://gw-api.pinduoduo.com/api"
# OAuth 授权页
PDD_OAUTH_URL = "https://mms.pinduoduo.com/oauth/authorize"
# 换取 access_token 的接口（这是拼多多 OAuth 的非通用网关接口）
PDD_TOKEN_URL = "https://gw-api.pinduoduo.com/api"

# OAuth 回调地址（部署时改成你的公网地址，本地开发可用内网穿透）
OAUTH_REDIRECT_URI = os.getenv("OAUTH_REDIRECT_URI", "http://127.0.0.1:5000/auth/callback")

# ============ Flask ============
FLASK_SECRET_KEY = os.getenv("FLASK_SECRET_KEY", "change-me-in-production-please")
FLASK_HOST = os.getenv("FLASK_HOST", "0.0.0.0")
FLASK_PORT = int(os.getenv("FLASK_PORT", "5000"))
FLASK_DEBUG = os.getenv("FLASK_DEBUG", "true").lower() == "true"

# ============ 上架规则 ============
class ListingConfig:
    DAILY_LIMIT = int(os.getenv("LISTING_DAILY_LIMIT", "10"))
    INTERVAL_SECONDS = int(os.getenv("LISTING_INTERVAL_SECONDS", "1800"))
    MIN_MARKUP_RATE = float(os.getenv("LISTING_MIN_MARKUP", "0.20"))
    PRICE_MIN = float(os.getenv("LISTING_PRICE_MIN", "0"))
    PRICE_MAX = float(os.getenv("LISTING_PRICE_MAX", "9999"))
    DAILY_SCHEDULE_TIMES = os.getenv("LISTING_SCHEDULE", "09:00,14:00,19:00").split(",")
    AUTO_OFFSHELF_DAYS = int(os.getenv("LISTING_OFFSHELF_DAYS", "7"))

LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")

# ============ 运行模式 ============
# MOCK_MODE=true 时，不调真实API，用内置模拟数据（用于演示/调试/无密钥环境）
# 设为 false + 填好 PDD_CLIENT_ID/SECRET/TOKEN 后自动切换到真实模式
MOCK_MODE = os.getenv("MOCK_MODE", "true").lower() != "false"
