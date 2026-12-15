"""用真实 cookies 调拼多多商家后台 API —— 试探正确的接口路径"""
import requests, json, sys

cookies = {
    "api_uid": "CiFwd2sfrRdefgBw5KGqAg==",
    "_nano_fp": "XpmbnqPql09YX0dqlT_bb94cD9tVoUuvfAtwaHMq",
    "webp": "true",
    "terminalFinger": "qokZDuL2PubTwd1Jn4R2NuMusZUXETdF",
    "windows_app_shop_token_23": "eyJ0IjoiNVhjZUxCVkJTWlhQc1RONGZ3VEpJelYzc2hRdWdRcmhUL0svR25VMTNOVTRlUnl2ZHZPR3lpYmtxSy9jT1c1eiIsInYiOjEsInMiOjIzLCJtIjo1NTc5ODM2NjEsInUiOjE3OTc4NTk5N30",
}

headers = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Referer": "https://mms.pinduoduo.com/",
    "Accept": "application/json, text/plain, */*",
    "X-Requested-With": "XMLHttpRequest",
}

# 拼多多商家后台内部 API 常见路径（已过时，需要试探）
endpoints = [
    # 商品相关
    ("POST", "https://mms.pinduoduo.com/api/goods/get-goods-list", {"goodsStatus": 0, "page": 1, "size": 20}),
    ("GET", "https://mms.pinduoduo.com/api/goods/list", {}),
    ("POST", "https://mms.pinduoduo.com/goods/goods_list/ajax", {"page": 1, "size": 20}),
    # 订单相关
    ("POST", "https://mms.pinduoduo.com/api/order/get-order-list", {"orderStatus": 0, "page": 1, "size": 20}),
    ("GET", "https://mms.pinduoduo.com/api/order/list", {}),
    # 店铺信息
    ("GET", "https://mms.pinduoduo.com/api/shop/info", {}),
    ("GET", "https://mms.pinduoduo.com/api/user/shop-info", {}),
    # 开放平台（gw-api）
    ("GET", "https://gw-api.pinduoduo.com/api/router", {}),
]

for method, url, body in endpoints:
    try:
        if method == "GET":
            r = requests.get(url, cookies=cookies, headers=headers, timeout=10)
        else:
            r = requests.post(url, cookies=cookies, headers=headers, json=body, timeout=10)
        ct = r.headers.get("content-type", "")
        is_json = "json" in ct
        first = r.text[:150].replace("\n", " ").replace("\r", "")
        # 只打印有意义的（非HTML错误页）
        if is_json and r.status_code == 200:
            print(f"✅ {method} {url}")
            print(f"   200 JSON → {first}")
        elif r.status_code == 302:
            print(f"🔄 {method} {url} → 302 redirect (登录态可能不对)")
        elif r.status_code != 200:
            print(f"❌ {method} {url} → {r.status_code}")
        else:
            print(f"📄 {method} {url} → {r.status_code} HTML page (cookies OK, 但路径不是API)")
    except Exception as e:
        print(f"❌ {method} {url} → FAIL {e}")
