"""
SQLite → Neon Postgres 一键迁移（简化版，直接 psycopg，跳过 SQLAlchemy 初始化）
"""
import os, sys, json, sqlite3, datetime, re
from pathlib import Path

BASE = Path(__file__).parent.parent.resolve()
sys.path.insert(0, str(BASE))

DB_URL = os.getenv("DATABASE_URL", "postgresql://neondb_owner:npg_7QbEwTvXeM6G@ep-empty-paper-bi81z76f.c-5.ap-southeast-1.aws.neon.tech/neondb?sslmode=require")
if DB_URL.startswith("postgres://"):
    DB_URL = DB_URL.replace("postgres://", "postgresql://", 1)

SQLITE = BASE / "data" / "pdd_agent.db"

print("=" * 50)
print("🚀 SQLite → Neon Postgres 迁移")
print(f"   SQLite: {SQLITE}")
print(f"   Neon:   {DB_URL.split('@')[-1][:50]}...")
print("=" * 50)

# ========== 1. 从 SQLite 导出 ==========
print("\n📤 步骤 1：导出 SQLite 数据...")
src = sqlite3.connect(str(SQLITE))
src.row_factory = sqlite3.Row

tables = ["users", "pdd_shops", "products", "shop_orders", "task_logs", "daily_stats"]
data = {}
for t in tables:
    rows = [dict(r) for r in src.execute(f"SELECT * FROM {t}").fetchall()]
    data[t] = rows
    print(f"   ✅ {t}: {len(rows)} 行")
src.close()

# ========== 2. 连接 Neon ==========
print("\n🔗 步骤 2：连接 Neon Postgres...")
import psycopg
pg = psycopg.connect(DB_URL)
pg.autocommit = True
cur = pg.cursor()

# 测试
cur.execute("SELECT version()")
print(f"   ✅ PostgreSQL {cur.fetchone()[0].split(',')[0].split()[-1]}")

# ========== 3. 建表 ==========
print("\n🏗️  步骤 3：创建表结构...")

SCHEMA = r"""
-- ===== users =====
CREATE TABLE IF NOT EXISTS users (
    id SERIAL PRIMARY KEY,
    username VARCHAR(80) UNIQUE NOT NULL,
    password_hash VARCHAR(255) NOT NULL,
    email VARCHAR(120),
    is_active BOOLEAN DEFAULT TRUE,
    is_admin BOOLEAN DEFAULT FALSE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- ===== pdd_shops =====
CREATE TABLE IF NOT EXISTS pdd_shops (
    id SERIAL PRIMARY KEY,
    user_id INTEGER REFERENCES users(id),
    shop_name VARCHAR(200) NOT NULL,
    pdd_shop_no VARCHAR(50),
    login_phone VARCHAR(20),
    login_password VARCHAR(255),
    login_method VARCHAR(20) DEFAULT 'oauth',
    cookies_json TEXT,
    access_token TEXT,
    token_expires_at TIMESTAMP,
    is_verified BOOLEAN DEFAULT FALSE,
    last_login_at TIMESTAMP,
    remark TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- ===== products =====
CREATE TABLE IF NOT EXISTS products (
    id SERIAL PRIMARY KEY,
    user_id INTEGER REFERENCES users(id),
    shop_id INTEGER REFERENCES pdd_shops(id),
    ddk_goods_id VARCHAR(100),
    ddk_goods_sign VARCHAR(200),
    source VARCHAR(20),
    source_url TEXT,
    purchase_price FLOAT,
    origin_price FLOAT,
    sale_price FLOAT,
    markup_rate FLOAT,
    profit_margin FLOAT,
    ddk_coupon_discount FLOAT,
    ddk_promotion_rate FLOAT,
    title VARCHAR(500),
    category_id VARCHAR(50),
    category_name VARCHAR(200),
    sales_count INTEGER DEFAULT 0,
    goods_image TEXT,
    gallery_images TEXT,
    min_group_price FLOAT,
    selected BOOLEAN DEFAULT FALSE,
    shop_category_id VARCHAR(50),
    shop_category_name VARCHAR(200),
    pdd_goods_id VARCHAR(100),
    status VARCHAR(20) DEFAULT 'pending',
    listed_at TIMESTAMP,
    listed_sales INTEGER DEFAULT 0,
    remark TEXT,
    launch_target_shop_id VARCHAR(50),
    launch_target_shop_name VARCHAR(200),
    purchase_source VARCHAR(50),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- ===== shop_orders =====
CREATE TABLE IF NOT EXISTS shop_orders (
    id SERIAL PRIMARY KEY,
    shop_id INTEGER REFERENCES pdd_shops(id),
    order_no VARCHAR(50) UNIQUE NOT NULL,
    order_status VARCHAR(20),
    order_time TIMESTAMP,
    goods_count INTEGER,
    goods_amount FLOAT,
    pay_amount FLOAT,
    discount_amount FLOAT,
    cost_amount FLOAT,
    profit_amount FLOAT,
    profit_margin FLOAT,
    receiver_name VARCHAR(100),
    receiver_phone VARCHAR(30),
    receiver_address TEXT,
    goods_snapshot TEXT,
    purchased_at TIMESTAMP,
    shipped_at TIMESTAMP,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- ===== task_logs =====
CREATE TABLE IF NOT EXISTS task_logs (
    id SERIAL PRIMARY KEY,
    task_type VARCHAR(50),
    status VARCHAR(20),
    detail TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- ===== daily_stats =====
CREATE TABLE IF NOT EXISTS daily_stats (
    id SERIAL PRIMARY KEY,
    stat_date DATE,
    shop_id INTEGER REFERENCES pdd_shops(id),
    total_orders INTEGER DEFAULT 0,
    total_amount FLOAT DEFAULT 0,
    total_profit FLOAT DEFAULT 0,
    total_goods INTEGER DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
"""

for stmt in SCHEMA.split(";"):
    stmt = stmt.strip()
    if stmt and not stmt.startswith("--"):
        try:
            cur.execute(stmt)
        except Exception as e:
            # 可能已经存在，忽略
            if "already exists" not in str(e):
                print(f"   ⚠️ {e}")

print("   ✅ 表结构创建完成")

# ========== 4. 迁移数据 ==========
print("\n📥 步骤 4：迁移数据...")

def _val(v):
    if v is None: return None
    if isinstance(v, bool): return v
    return v

def _clean_cols(cols):
    """把 SQLite 的 snake_case 列名转成有效的 Postgres 列名"""
    return [c for c in cols]

# Postgres 不支持的字段映射（时间类型转换）
def _adapt(v, col_type_hint="text"):
    if v is None: return None
    if isinstance(v, str) and col_type_hint in ("timestamp", "date"):
        # 尝试解析常见格式
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
            try:
                return datetime.datetime.strptime(v, fmt) if "H" in fmt else datetime.datetime.strptime(v, fmt).date()
            except ValueError:
                continue
        return v  # 转不了就原样
    return v

total = 0
TABLE_MAP = {
    "users": "users",
    "pdd_shops": "pdd_shops",
    "products": "products",
    "shop_orders": "shop_orders",
    "task_logs": "task_logs",
    "daily_stats": "daily_stats",
}

# 列类型提示（帮助时间转换）
COLUMN_HINTS = {
    "users": {"created_at": "timestamp", "updated_at": "timestamp"},
    "pdd_shops": {"token_expires_at": "timestamp", "last_login_at": "timestamp", "created_at": "timestamp", "updated_at": "timestamp"},
    "products": {"listed_at": "timestamp", "created_at": "timestamp", "updated_at": "timestamp"},
    "shop_orders": {"order_time": "timestamp", "purchased_at": "timestamp", "shipped_at": "timestamp", "created_at": "timestamp", "updated_at": "timestamp"},
    "task_logs": {"created_at": "timestamp"},
    "daily_stats": {"stat_date": "date", "created_at": "timestamp"},
}

for sqlite_t, pg_t in TABLE_MAP.items():
    rows = data.get(sqlite_t, [])
    if not rows:
        # 还是清空一下目标表
        try: cur.execute(f"TRUNCATE TABLE {pg_t} CASCADE")
        except: pass
        print(f"   ⏭️  {pg_t}: 空，跳过")
        continue
    
    # 清空
    try: cur.execute(f"TRUNCATE TABLE {pg_t} CASCADE")
    except: pass
    
    hints = COLUMN_HINTS.get(sqlite_t, {})
    
    for row in rows:
        cols = list(row.keys())
        vals = [_adapt(row[c], hints.get(c, "text")) for c in cols]
        placeholders = ",".join(["%s"] * len(cols))
        col_names = ",".join(cols)
        sql = f"INSERT INTO {pg_t} ({col_names}) VALUES ({placeholders})"
        try:
            cur.execute(sql, vals)
        except Exception as e:
            print(f"   ❌ {pg_t} 插入失败：{e}")
            print(f"      SQL: {sql[:80]}...")
            pg.rollback()
            continue
    
    # 重置自增序列
    try:
        seq = f"{pg_t}_id_seq"
        cur.execute(f"SELECT setval('{seq}', COALESCE((SELECT MAX(id) FROM {pg_t}), 0) + 1)")
    except Exception as e:
        pass  # 可能没序列（没 id 列）
    
    total += len(rows)
    print(f"   ✅ {pg_t}: {len(rows)} 行")

pg.close()

print(f"\n🎉 迁移完成！共 {total} 行数据 → Neon Postgres")
print(f"   现在启动系统：")
print(f'   $env:DATABASE_URL="{DB_URL}"')
print(f"   python run.py prod")
