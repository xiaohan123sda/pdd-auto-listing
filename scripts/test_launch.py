import requests
s = requests.Session()
# 登录
s.post("http://127.0.0.1:5000/login", data={"username":"admin","password":"admin123"})
# 查选品池
r = s.get("http://127.0.0.1:5000/api/pool")
pool = r.json().get("data", [])
print(f"选品池 {len(pool)} 件")
for p in pool:
    print(f"  id={p['id']} price={p['purchase_price']} cat={p.get('shop_category_id','')}")
# 上架
if pool:
    plan = [{"product_id": p["id"], "shop_id": None} for p in pool]
    r2 = s.post("http://127.0.0.1:5000/api/launch", json={"launch_plan": plan, "markup_rate": 0.2})
    print(f"上架: {r2.status_code}")
    print(r2.text)
