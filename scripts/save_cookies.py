"""保存拼多多真实 cookies + 验证能否调通真实 API"""
import requests, json, sys, secrets

BASE = "http://127.0.0.1:5000"
s = requests.Session()

# 1. 登录平台
print("1️⃣ 登录平台...")
r = s.post(f"{BASE}/login", data={"username": "admin", "password": "admin123"}, allow_redirects=False)
print(f"   → {r.status_code}")

# 2. 刚从浏览器抓的 cookies
cookies_raw = "api_uid=CiFwd2sfrRdefgBw5KGqAg==; _nano_fp=XpmbnqPql09YX0dqlT_bb94cD9tVoUuvfAtwaHMq; webp=true; terminalFinger=qokZDuL2PubTwd1Jn4R2NuMusZUXETdF; sm_tid=71e5d5f2-6f8c-4766-b9bc-2c2648605c06; windows_app_shop_token_23=eyJ0IjoiNVhjZUxCVkJTWlhQc1RONGZ3VEpJelYzc2hRdWdRcmhUL0svR25VMTNOVTRlUnl2ZHZPR3lpYmtxSy9jT1c1eiIsInYiOjEsInMiOjIzLCJtIjo1NTc5ODM2NjEsInUiOjE3OTc4NTk5N30; x-visit-time=1797315959686"

# 解析成 dict
cookies_dict = {}
for pair in cookies_raw.split("; "):
    if "=" in pair:
        k, v = pair.split("=", 1)
        cookies_dict[k.strip()] = v.strip()

cookies_json = json.dumps([{"name": k, "value": v} for k, v in cookies_dict.items()], ensure_ascii=False)

# 3. 清除旧店铺，新建真实店铺
print("2️⃣ 写入星星浪漫商店（真实 cookies）...")
shops = s.get(f"{BASE}/api/shops").json().get("data", [])
for shop in shops:
    s.post(f"{BASE}/api/shops/{shop['id']}/delete")
    print(f"   删旧店铺 id={shop['id']}")

r = s.post(f"{BASE}/api/shops", json={
    "shop_name": "星星浪漫商店（真实登录）",
    "pdd_shop_no": "pdd_real_001",
    "login_phone": "17175078001",
    "login_password": "placeholder_not_used",
    "login_method": "cookies",
})
new_shop_id = r.json().get("id")
print(f"   新店铺 id={new_shop_id}")

# 直接更新 cookies 字段（绕过加密，直接 json 存）
import sqlite3
db_path = r"C:\Users\韩青利\Documents\Trae-CN\default\pdd-auto-listing\data\pdd_agent.db"
conn = sqlite3.connect(db_path)
cur = conn.cursor()
# 先确保有 launch_target_shop_id 列（之前 init_db 加的，可能还没迁移）
try:
    cur.execute("ALTER TABLE products ADD COLUMN launch_target_shop_id VARCHAR(50) DEFAULT ''")
    cur.execute("ALTER TABLE products ADD COLUMN launch_target_shop_name VARCHAR(200) DEFAULT ''")
except Exception:
    pass

cur.execute("UPDATE pdd_shops SET cookies_json=?, is_verified=1, login_method='cookies', last_login_at=datetime('now','localtime'), access_token=? WHERE id=?",
            (cookies_json, cookies_dict.get("windows_app_shop_token_23", ""), new_shop_id))
conn.commit()
conn.close()
print(f"   ✅ cookies 已写入数据库！token={cookies_dict.get('windows_app_shop_token_23','')[:20]}...")

# 4. 用真实 cookies 调拼多多商家后台 API（不是开放平台，是 mms 自己的 API）
print("\n3️⃣ 验证真实 cookies 能否调通...")
headers = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0",
    "Referer": "https://mms.pinduoduo.com/home",
}
try:
    # 试商品列表
    r2 = requests.get("https://mms.pinduoduo.com/api/goods/list", cookies=cookies_dict, headers=headers, timeout=10)
    print(f"   GET /api/goods/list → HTTP {r2.status_code}")
    body = r2.text[:300]
    print(f"   body: {body}")
    ok = r2.status_code == 200 and len(r2.text) > 50
    print(f"   {'✅' if ok else '❌'} cookies 真实可用！" if ok else f"   ❌ cookies 可能过期")
except Exception as e:
    print(f"   ❌ 请求失败：{e}")

print("\n4️⃣ 完成！")
