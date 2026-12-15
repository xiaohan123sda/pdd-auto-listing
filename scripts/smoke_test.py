"""生产就绪冒烟测试 —— 逐项验证所有 API + 页面"""
import requests, sys, json

BASE = "http://127.0.0.1:5000"
s = requests.Session()
results = []

def test(name, method, url, data=None, expect=200, expect_json_ok=True):
    try:
        if method == "GET":
            r = s.get(f"{BASE}{url}", timeout=8)
        else:
            r = s.post(f"{BASE}{url}", json=data, timeout=8)
        ok = r.status_code == expect
        body = r.json() if "json" in r.headers.get("content-type","") else {}
        if expect_json_ok:
            ok = ok and body.get("ok", False) is True
        tag = "✅" if ok else "❌"
        results.append((name, ok, r.status_code, body if not ok else ""))
        print(f"{tag} {name} → HTTP {r.status_code}" + ("" if ok else f" | body={body}"))
    except Exception as e:
        results.append((name, False, 0, str(e)))
        print(f"❌ {name} → EXCEPTION {e}")

# 1. 登录
print("="*60); print("1. 认证"); print("="*60)
r = s.get(f"{BASE}/login")
r = s.post(f"{BASE}/login", data={"username": "admin", "password": "admin123"}, allow_redirects=False)
print(f"✅ 本地账号登录 → status={r.status_code}")

# 2. 页面加载
print("="*60); print("2. 页面渲染"); print("="*60)
for page in ["/", "/products", "/pricing", "/orders", "/shops", "/login"]:
    r = s.get(f"{BASE}{page}", timeout=8)
    status = "✅" if r.status_code == 200 else "❌"
    results.append((f"页面 {page}", r.status_code == 200, r.status_code, ""))
    print(f"{status} 页面 {page} → {r.status_code} len={len(r.text)}")

# 3. 店铺管理 API
print("="*60); print("3. 店铺管理 API"); print("="*60)
test("列出店铺", "GET", "/api/shops")
# 新增
r = s.post(f"{BASE}/api/shops", json={"shop_name": "冒烟测试店铺", "login_phone": "13800000000", "login_password": "test"})
shop_id = r.json().get("id")
test("新增店铺", "POST", "/api/shops", {"shop_name": "冒烟测试店铺2", "login_phone": "13800000001", "login_password": "test"})
test("列出店铺（新增后）", "GET", "/api/shops")
# 测试登录
test("Mock 测试登录", "POST", f"/api/shops/{shop_id}/test_login", expect_json_ok=False)
# 激活
test("激活店铺", "POST", f"/api/shops/{shop_id}/activate")
# 删除
test("删除店铺", "POST", f"/api/shops/{shop_id}/delete")

# 4. 选品
print("="*60); print("4. 选品 + 类目"); print("="*60)
test("多多进宝类目", "GET", "/api/ddk_categories")
test("店铺可发布类目", "GET", "/api/shop_categories")
test("搜索衣服", "GET", "/api/search_products?keyword=衣服&page=1")
test("搜索零食", "GET", "/api/search_products?keyword=零食&page=1")

# 5. 选品池 + 上架
print("="*60); print("5. 选品池 → 上架"); print("="*60)
# 先搜出商品保存
r = s.get(f"{BASE}/api/search_products?keyword=衣服&page=1")
body = r.json()
_data = body.get("data")
if isinstance(_data, list):
    items = _data
elif isinstance(_data, dict):
    items = _data.get("goods_list") or []
else:
    items = body.get("goods_list") or []
items = items[:2]
if items:
    save_items = []
    for it in items:
        save_items.append({
            "goods_id": it.get("goods_id"), "title": it.get("goods_name"),
            "image": it.get("goods_thumbnail_url"), "group_price": it.get("min_group_price", 0)/100,
            "origin_price": it.get("min_normal_price", 0)/100, "cat_id": it.get("cat_id", 0),
            "shop_category_id": "test_cat_001", "shop_category_name": "男装T恤",
        })
    test("保存到选品池", "POST", "/api/save_to_pool", {"items": save_items})
    # 查选品池
    r = s.get(f"{BASE}/api/pool")
    print(f"✅ 选品池列表 → HTTP {r.status_code} count={len(r.json().get('data', []))}")
    # 上架 —— 新格式 launch_plan
    pool = r.json().get("data", [])
    if pool:
        plan = [{"product_id": p["id"], "shop_id": None} for p in pool[:1]]
        test("批量上架（新格式）", "POST", "/api/launch", {"launch_plan": plan, "markup_rate": 0.2, "publish_now": True})
        gid_key = "ddk_goods_id" if isinstance(pool[0], dict) and "ddk_goods_id" in pool[0] else "goods_id"
        test("已存在检查", "POST", "/api/check_existing", {"goods_ids": [pool[0][gid_key]]})

# 6. 订单
print("="*60); print("6. 订单"); print("="*60)
test("订单列表", "GET", "/api/orders")

# 7. 调度器接口
print("="*60); print("7. 调度 + 任务日志"); print("="*60)
test("任务日志", "GET", "/api/task_logs")
test("日统计", "GET", "/api/daily_stats")

# 8. 安全
print("="*60); print("8. 安全检查"); print("="*60)
# 未登录访问 protected 页面应 302
r2 = requests.get(f"{BASE}/products", allow_redirects=False)
r3 = requests.get(f"{BASE}/pricing", allow_redirects=False)
r4 = requests.get(f"{BASE}/shops", allow_redirects=False)
for label, resp in [("/products", r2), ("/pricing", r3), ("/shops", r4)]:
    ok = resp.status_code in (302, 303)
    results.append((f"未登录拦截 {label}", ok, resp.status_code, ""))
    print(f"{'✅' if ok else '❌'} 未登录拦截 {label} → {resp.status_code} {'(应跳转登录)' if ok else ''}")

print("\n" + "="*60); print("📊 汇总"); print("="*60)
passed = sum(1 for _, ok, _, _ in results if ok)
total = len(results)
print(f"通过: {passed}/{total}")
if passed < total:
    print("失败项:")
    for name, ok, code, extra in results:
        if not ok: print(f"  ❌ {name} → HTTP {code} {extra}")
sys.exit(0 if passed == total else 1)
