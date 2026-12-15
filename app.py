"""
拼多多自动上架管理平台 — Flask 主应用

路由一览:
  /                → 运营看板（首页）
  /login           → 拼多多OAuth授权入口
  /auth/callback   → OAuth回调
  /products        → 选品市场（多多进宝搜索）
  /pricing         → 批量定价 & 上架
  /orders          → 订单列表
  /api/*           → AJAX 数据接口
"""
import json
import os
import time
import datetime
from functools import wraps

from flask import Flask, render_template, request, redirect, url_for, session, jsonify, flash
from sqlalchemy import func

from config import FLASK_SECRET_KEY, FLASK_HOST, FLASK_PORT, FLASK_DEBUG, MOCK_MODE
from db.database import init_db, get_session
from db.models import User, PddShop, Product, ShopToken, ShopOrder, TaskLog, DailyStats
from api import pdd_client as pdd
from api.pdd_client import PDDError
from utils.logger import log
from utils import crypto
from werkzeug.security import generate_password_hash, check_password_hash

# -------- Flask 初始化 --------
app = Flask(__name__)
app.secret_key = FLASK_SECRET_KEY


# 🆕 模板上下文：让所有模板能直接用 current_user / get_my_shops
@app.context_processor
def inject_globals():
    return dict(
        current_user=current_user(),
        get_my_shops=lambda: _get_my_shops(),
        MOCK_MODE=MOCK_MODE,
    )


def _get_my_shops():
    """返回当前登录用户绑定的所有店铺（用于顶栏概览）"""
    uid = session.get("user_id")
    if not uid: return []
    db = get_session()
    try:
        shops = db.query(PddShop).filter(PddShop.owner_id == uid).all()
        return shops
    finally:
        db.close()

# ============ 生产安全中间件 ============
@app.after_request
def add_security_headers(resp):
    """所有响应加安全头"""
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "SAMEORIGIN"
    resp.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    resp.headers["X-XSS-Protection"] = "1; mode=block"
    return resp


# ============ 工具装饰器 ============
def login_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if not session.get("user_id"):
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return wrapper


def current_user() -> User | None:
    uid = session.get("user_id")
    if not uid:
        return None
    db = get_session()
    try:
        return db.query(User).get(uid)
    finally:
        db.close()


# 🆕 替代 get_active_token()：取当前活跃的拼多多店铺（多店铺时返回 is_active 的那个）
def get_active_shop() -> PddShop | None:
    uid = session.get("user_id")
    if not uid:
        return None
    db = get_session()
    try:
        # 优先拿 is_active=True 的
        shop = db.query(PddShop).filter(
            PddShop.owner_id == uid, PddShop.is_active == True
        ).first()
        if not shop:
            # 退而求其次拿第一个
            shop = db.query(PddShop).filter(PddShop.owner_id == uid).first()
        return shop
    finally:
        db.close()


# ============ 兼容旧 ShopToken 逻辑 ============
def get_active_token() -> ShopToken | None:
    """旧 ShopToken OAuth 方式，逐步废弃，被 PddShop 取代"""
    sid = session.get("token_id")
    if not sid:
        return None
    db = get_session()
    try:
        return db.query(ShopToken).filter(ShopToken.id == sid, ShopToken.is_active == True).first()
    finally:
        db.close()


# ============ 页面路由 ============
@app.route("/")
@login_required
def dashboard():
    """运营看板首页"""
    return render_template("dashboard.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    """🆕 本地账号登录（替代旧 OAuth 入口）"""
    db = get_session()
    try:
        init_db()  # 确保有默认账号
        user = None

        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")
            user = db.query(User).filter(User.username == username).first()
            if not user or not user.is_active or not check_password_hash(user.password_hash, password):
                flash("用户名或密码错误", "error")
                return render_template("login.html", MOCK_MODE=MOCK_MODE)

            session["user_id"] = user.id
            session["username"] = user.username
            session["display_name"] = user.display_name or user.username
            user.last_login_at = datetime.datetime.now()
            db.commit()

            # Mock 模式自动建个 mock 店铺
            if MOCK_MODE:
                if not db.query(PddShop).filter(PddShop.owner_id == user.id).first():
                    import secrets as _s
                    shop = PddShop(
                        owner_id=user.id,
                        shop_name="星星浪漫商店（Mock）",
                        pdd_shop_no="pdd_mock_demo",
                        access_token=f"mock_{_s.token_hex(16)}",
                        is_active=True,
                        is_verified=True,
                        login_method="mock",
                    )
                    db.add(shop)
                    db.commit()
                flash("🟢 Mock 模式已自动登录（admin / admin123 或 demo / demo123）", "info")
            else:
                flash(f"👋 欢迎回来，{user.display_name or user.username}", "success")

            log.info(f"用户登录: {user.username}")
            return redirect(url_for("dashboard"))

        # GET 渲染
        return render_template("login.html", MOCK_MODE=MOCK_MODE)
    finally:
        db.close()


@app.route("/logout")
def logout():
    session.clear()
    flash("已退出登录", "info")
    return redirect(url_for("login"))


@app.route("/auth/callback")
def auth_callback():
    """拼多多 OAuth 回调"""
    code = request.args.get("code")
    state = request.args.get("state", "")
    if not code:
        flash("授权失败：未拿到 code", "error")
        return redirect(url_for("login"))

    try:
        result = pdd.exchange_token(code)
    except PDDError as e:
        flash(f"换取 access_token 失败: {e}", "error")
        return redirect(url_for("login"))

    access_token = result.get("access_token", "")
    refresh_token = result.get("refresh_token", "")
    expires_at = None
    if result.get("expires_in"):
        expires_at = datetime.datetime.now() + datetime.timedelta(seconds=int(result["expires_in"]))

    db = get_session()
    try:
        # 先尝试查找已有的 token 记录，更新；没有则新建
        token = db.query(ShopToken).filter(ShopToken.is_active == True).first()
        if token:
            token.access_token = access_token
            token.refresh_token = refresh_token
            token.expires_at = expires_at
        else:
            token = ShopToken(
                access_token=access_token,
                refresh_token=refresh_token,
                expires_at=expires_at,
                pdd_duo_id=state or "",
                shop_name="已授权店铺",
            )
            db.add(token)
        db.commit()
        session["token_id"] = token.id
        session["shop_name"] = token.shop_name or "已授权店铺"
        flash("拼多多店铺授权成功！", "success")
    finally:
        db.close()

    return redirect(url_for("dashboard"))


@app.route("/products")
@login_required
def products_page():
    """选品市场"""
    return render_template("products.html")


@app.route("/pricing")
@login_required
def pricing_page():
    """批量定价 & 上架"""
    return render_template("pricing.html")


@app.route("/orders")
@login_required
def orders_page():
    """订单列表"""
    return render_template("orders.html")


# ============ 🆕 拼多多店铺管理 ============
@app.route("/shops")
@login_required
def shops_page():
    """拼多多店铺管理页面"""
    return render_template("shops.html")


@app.route("/api/shops", methods=["GET"])
def api_list_shops():
    """列出当前用户绑定的所有拼多多店铺"""
    uid = session.get("user_id")
    if not uid: return jsonify({"ok": False, "msg": "未登录"}), 401
    db = get_session()
    try:
        shops = db.query(PddShop).filter(PddShop.owner_id == uid).order_by(PddShop.is_active.desc()).all()
        return jsonify({"ok": True, "data": [{
            "id": s.id,
            "shop_name": s.shop_name,
            "pdd_shop_no": s.pdd_shop_no,
            "login_phone": s.login_phone or "",
            "login_method": s.login_method,
            "is_active": s.is_active,
            "is_verified": s.is_verified,
            "last_login_at": s.last_login_at.strftime("%Y-%m-%d %H:%M") if s.last_login_at else "",
            "created_at": s.created_at.strftime("%Y-%m-%d %H:%M") if s.created_at else "",
            "need_login": bool(s.login_phone and s.login_password and not s.is_verified),
        } for s in shops]})
    finally:
        db.close()


@app.route("/api/shops", methods=["POST"])
def api_create_shop():
    """新增/编辑店铺绑定"""
    uid = session.get("user_id")
    if not uid: return jsonify({"ok": False, "msg": "未登录"}), 401
    d = request.get_json() or {}
    db = get_session()
    try:
        shop_id = d.get("id")
        if shop_id:
            shop = db.query(PddShop).filter(PddShop.id == shop_id, PddShop.owner_id == uid).first()
            if not shop: return jsonify({"ok": False, "msg": "店铺不存在"}), 404
        else:
            shop = PddShop(owner_id=uid)

        shop.shop_name = d.get("shop_name", "").strip() or "未命名店铺"
        shop.pdd_shop_no = d.get("pdd_shop_no", "")
        phone = d.get("login_phone", "").strip()
        pwd = d.get("login_password", "")
        shop.login_phone = phone
        if pwd and not pwd.startswith(("AES:", "XOR:")):
            shop.login_password = crypto.encrypt(pwd)
        elif pwd:
            shop.login_password = pwd
        shop.login_method = d.get("login_method", "cookies")
        db.add(shop)
        db.commit()

        # 如果是第一个店铺，自动激活
        if not shop_id:
            count = db.query(PddShop).filter(PddShop.owner_id == uid).count()
            if count == 1:
                shop.is_active = True
                db.commit()

        return jsonify({"ok": True, "id": shop.id})
    finally:
        db.close()


@app.route("/api/shops/<int:shop_id>/delete", methods=["POST"])
def api_delete_shop(shop_id):
    uid = session.get("user_id")
    db = get_session()
    try:
        shop = db.query(PddShop).filter(PddShop.id == shop_id, PddShop.owner_id == uid).first()
        if not shop: return jsonify({"ok": False, "msg": "店铺不存在"}), 404
        was_active = shop.is_active
        db.delete(shop)
        db.commit()
        # 如果删的是 active 的，激活剩下的第一个
        if was_active:
            next_one = db.query(PddShop).filter(PddShop.owner_id == uid).first()
            if next_one:
                next_one.is_active = True
                db.commit()
        return jsonify({"ok": True})
    finally:
        db.close()


@app.route("/api/shops/<int:shop_id>/activate", methods=["POST"])
def api_activate_shop(shop_id):
    """切换当前活跃店铺"""
    uid = session.get("user_id")
    db = get_session()
    try:
        # 把所有都设为不 active
        db.query(PddShop).filter(PddShop.owner_id == uid).update({"is_active": False})
        shop = db.query(PddShop).filter(PddShop.id == shop_id, PddShop.owner_id == uid).first()
        if not shop: return jsonify({"ok": False, "msg": "店铺不存在"}), 404
        shop.is_active = True
        db.commit()
        session["active_shop_id"] = shop.id
        session["active_shop_name"] = shop.shop_name
        flash(f"已切换到店铺：{shop.shop_name}", "success")
        return jsonify({"ok": True})
    finally:
        db.close()


@app.route("/api/shops/<int:shop_id>/test_login", methods=["POST"])
def api_test_login(shop_id):
    """🆕 测试自动登录 —— Playwright 打开拼多多商家后台，账号密码自动填写，获取 cookies"""
    uid = session.get("user_id")
    if not uid: return jsonify({"ok": False, "msg": "未登录"}), 401
    db = get_session()
    try:
        shop = db.query(PddShop).filter(PddShop.id == shop_id, PddShop.owner_id == uid).first()
        if not shop: return jsonify({"ok": False, "msg": "店铺不存在"}), 404
        if not shop.login_phone or not shop.login_password:
            return jsonify({"ok": False, "msg": "请先填写登录手机号和密码"}), 400

        # ========== 真实自动登录（Playwright） ==========
        if not MOCK_MODE:
            try:
                result = _auto_login_pdd(shop.login_phone, crypto.decrypt(shop.login_password))
                shop.cookies_json = json.dumps(result.get("cookies", []), ensure_ascii=False)
                shop.is_verified = True
                shop.last_login_at = datetime.datetime.now()
                db.commit()
                return jsonify({"ok": True, "msg": f"自动登录成功！店铺：{shop.shop_name}"})
            except Exception as e:
                log.error(f"自动登录失败: {e}")
                return jsonify({"ok": False, "msg": f"登录失败：{e}"})

        # ========== Mock 模式：模拟登录成功 ==========
        import secrets as _s
        shop.access_token = f"mock_token_{_s.token_hex(16)}"
        shop.cookies_json = json.dumps([{"name": "pdd_mock", "value": _s.token_hex(8)}])
        shop.is_verified = True
        shop.last_login_at = datetime.datetime.now()
        db.commit()
        return jsonify({"ok": True, "msg": "🟢 Mock 模式登录成功！（真实模式将自动打开浏览器登录）"})
    finally:
        db.close()


def _auto_login_pdd(phone: str, password: str) -> dict:
    """用 Playwright 打开拼多多商家后台，账号密码登录，返回 cookies"""
    # 延迟导入——没装 playwright 时给出明确错误
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise Exception("请先安装 playwright: pip install playwright && playwright install chromium")

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)  # 第一次 headless=False 让你能看到
        page = browser.new_page()
        try:
            page.goto("https://mms.pinduoduo.com/home", wait_until="networkidle", timeout=30000)
            # 填写手机号
            phone_input = page.locator('input[placeholder*="手机"], input[name*="phone"], input[type="tel"]').first
            phone_input.fill(phone, timeout=5000)
            # 填写密码
            pwd_input = page.locator('input[type="password"]').first
            pwd_input.fill(password, timeout=5000)
            # 点登录
            btn = page.locator('button:has-text("登录"), button:has-text("登 录"), button:has-text("下一步")').first
            btn.click(timeout=5000)
            page.wait_for_load_state("networkidle", timeout=20000)
            cookies = page.context.cookies()
            return {"cookies": cookies}
        finally:
            browser.close()





# ============ API 接口 ============

# ---------- 选品搜索 ----------
@app.route("/api/search_products", methods=["GET", "POST"])
def api_search_products():
    """调用多多进宝接口搜索商品（GET/POST 双支持，方便调试）"""
    token = None if MOCK_MODE else get_active_token()
    if not MOCK_MODE and not token:
        return jsonify({"ok": False, "msg": "未授权"}), 401

    # GET 和 POST 统一处理
    if request.method == "GET":
        keyword = request.args.get("keyword", "")
        category_id = int(request.args.get("cat_id", 0) or request.args.get("category_id", 0) or 0)
        sort_type = int(request.args.get("sort_type", 1) or 1)
        page = int(request.args.get("page", 1) or 1)
        page_size = min(int(request.args.get("page_size", 20) or 20), 50)
    else:
        data = request.get_json() or {}
        keyword = data.get("keyword", "")
        category_id = int(data.get("category_id", 0) or data.get("cat_id", 0) or 0)
        sort_type = int(data.get("sort_type", 1) or 1)
        page = int(data.get("page", 1) or 1)
        page_size = min(int(data.get("page_size", 20) or 20), 50)

    try:
        resp = pdd.search_ddk_goods(
            keyword=keyword,
            category_id=category_id,
            sort_type=sort_type,
            page=page,
            page_size=page_size,
            access_token=(token.access_token if token else ""),
        )
    except PDDError as e:
        return jsonify({"ok": False, "msg": str(e)}), 500

    # 统一字段映射
    items = resp.get("goods_list", []) or []
    mapped = []
    for it in items:
        mapped.append({
            "goods_id": it.get("goods_id"),
            "title": it.get("goods_name", ""),
            "image": it.get("image_url", ""),
            "gallery": it.get("gallery_urls", []),
            "origin_price": float(it.get("min_normal_price", 0)) / 100,   # 多多进宝价格单位是分
            "group_price": float(it.get("min_group_price", 0)) / 100,
            "coupon_discount": float(it.get("coupon_discount", 0)) / 100,
            "promotion_rate": it.get("promotion_rate", 0),                  # 佣金比例
            "sales_tip": it.get("sales_tip", ""),
            "desc": it.get("goods_desc", ""),
            "cat_id": it.get("cat_id", 0),
        })
    return jsonify({"ok": True, "data": mapped})


@app.route("/api/ddk_categories")
def api_ddk_categories():
    """多多进宝类目列表"""
    token = get_active_token()
    if not token:
        # 返回内置 Mock 类目，方便前端先跑通UI
        cats = [
            {"cat_id": 1, "cat_name": "家居生活"}, {"cat_id": 2, "cat_name": "数码电子"},
            {"cat_id": 3, "cat_name": "服饰鞋包"}, {"cat_id": 4, "cat_name": "美妆个护"},
            {"cat_id": 5, "cat_name": "食品饮料"}, {"cat_id": 6, "cat_name": "母婴玩具"},
            {"cat_id": 7, "cat_name": "运动户外"}, {"cat_id": 8, "cat_name": "汽车用品"},
            {"cat_id": 9, "cat_name": "家纺家居"}, {"cat_id": 10, "cat_name": "宠物用品"},
        ]
        return jsonify({"ok": True, "data": cats})
    try:
        resp = pdd.get_ddk_categories(access_token=token.access_token)
        cats = (resp.get("goods_cats_list")
                or resp.get("goods_categories_list")
                or resp.get("goods_cats")
                or [])
        return jsonify({"ok": True, "data": cats})
    except PDDError as e:
        return jsonify({"ok": False, "msg": str(e)})


# ---------- 查重检查 ----------
@app.route("/api/check_existing", methods=["POST"])
def api_check_existing():
    """
    批量检查选品市场里的 goods_id 是否已经在系统中（入池/已上架/已下架等）
    返回 {goods_id: {"status": "listed"|"pending"|"off_shelf"|null, "product_id": 123}}
    """
    data = request.get_json() or {}
    goods_ids = [str(g) for g in data.get("goods_ids", [])]
    if not goods_ids:
        return jsonify({"ok": True, "data": {}})
    db = get_session()
    try:
        results = {}
        rows = db.query(Product.ddk_goods_id, Product.id, Product.status, Product.pdd_goods_id)\
            .filter(Product.ddk_goods_id.in_(goods_ids)).all()
        for gid, pid, status, pdd_gid in rows:
            results[gid] = {
                "status": status,          # listed / pending / draft / off_shelf / off_failed
                "product_id": pid,
                "pdd_goods_id": pdd_gid,
            }
        return jsonify({"ok": True, "data": results})
    finally:
        db.close()


# ---------- 选品入库 ----------
@app.route("/api/save_to_pool", methods=["POST"])
def api_save_to_pool():
    """把多选的商品保存到本地选品池（支持直接带 shop_category_id，返回 product ids）"""
    data = request.get_json() or {}
    items = data.get("items", [])
    db = get_session()
    try:
        saved_ids = []  # 🆕 Product.id 列表，给直接上架链路用
        for it in items:
            gid = str(it.get("goods_id", ""))
            existing = db.query(Product).filter(Product.ddk_goods_id == gid).first()
            if existing:
                # 🆕 已存在也返回 id，支持重复"直接上架"
                saved_ids.append(existing.id)
                continue

            shop_cat_id = it.get("shop_category_id")
            shop_cat_name = it.get("shop_category_name", "")
            product = Product(
                ddk_goods_id=gid,
                source="ddk",
                source_url=f"https://mobile.yangkeduo.com/goods.html?goods_id={gid}",
                purchase_price=float(it.get("group_price", 0) or it.get("purchase_price", 0) or 0),
                origin_price=float(it.get("origin_price", 0) or 0),
                ddk_coupon_discount=float(it.get("coupon_discount", 0) or 0),
                ddk_promotion_rate=float(it.get("promotion_rate", 0) or 0),
                title=it.get("title", ""),
                category_id=str(it.get("cat_id", "")),
                sales_count=_parse_sales(it.get("sales_tip", "")),
                goods_image=it.get("image") or it.get("goods_image", ""),
                gallery_images=json.dumps(it.get("gallery", []), ensure_ascii=False),
                min_group_price=float(it.get("group_price", 0) or 0),
                markup_rate=0.20,
            shop_category_id=str(shop_cat_id) if shop_cat_id else None,
                shop_category_name=shop_cat_name,
            )
            price = round(product.purchase_price * (1 + product.markup_rate), 2)
            product.sale_price = price
            product.profit_margin = round(
                (price - product.purchase_price) / price * 100, 2) if price else 0
            db.add(product)
            db.flush()  # 拿到 product.id
            saved_ids.append(product.id)
        db.commit()
        return jsonify({"ok": True, "saved": len(saved_ids), "saved_ids": saved_ids})
    finally:
        db.close()


def _parse_sales(sales_tip: str) -> int:
    """解析 '已拼1.2万件' 这种文字"""
    if not sales_tip:
        return 0
    try:
        s = sales_tip.replace("已拼", "").replace("件", "").replace("+", "").strip()
        if "万" in s:
            return int(float(s.replace("万", "")) * 10000)
        return int(float(s))
    except Exception:
        return 0


# ---------- 对象存储 ----------
@app.route("/api/storage_status")
def api_storage_status():
    """返回当前对象存储配置状态（Dashboard 用）"""
    from utils.storage import status as storage_status
    return jsonify({"ok": True, "data": storage_status()})


@app.route("/api/products/<int:pid>/migrate_image", methods=["POST"])
def api_migrate_product_image(pid):
    """把单个商品的图片转存到对象存储（避免拼多多 CDN 被限流/封）"""
    from utils.storage import upload_from_url
    db = get_session()
    try:
        p = db.query(Product).get(pid)
        if not p or not p.goods_image:
            return jsonify({"ok": False, "msg": "商品不存在或无图片"}), 404
        
        result = upload_from_url(p.goods_image)
        if result.get("skipped") or result.get("error"):
            return jsonify({"ok": False, "msg": "转存跳过或失败", "detail": result})
        
        old_url = p.goods_image
        p.goods_image = result["url"]
        db.commit()
        return jsonify({"ok": True, "old_url": old_url, "new_url": result["url"], "provider": result["provider"]})
    finally:
        db.close()


@app.route("/api/products/batch_migrate_images", methods=["POST"])
def api_batch_migrate_images():
    """批量转存选品池所有商品图片到对象存储"""
    from utils.storage import batch_migrate
    db = get_session()
    try:
        products = db.query(Product).filter(Product.status.in_(["pending", "listed"])).all()
        result = batch_migrate(products)
        db.commit()
        return jsonify({"ok": True, "data": result})
    finally:
        db.close()


# ---------- 选品池管理 ----------
@app.route("/api/pool", methods=["GET"])
def api_pool_list():
    """选品池列表"""
    db = get_session()
    try:
        page = int(request.args.get("page", 1))
        page_size = int(request.args.get("size", 20))
        status = request.args.get("status", "")
        q = request.args.get("q", "").strip()

        query = db.query(Product)
        if status:
            query = query.filter(Product.status == status)
        if q:
            query = query.filter(Product.title.contains(q))

        total = query.count()
        items = query.order_by(Product.created_at.desc())\
                     .offset((page - 1) * page_size).limit(page_size).all()

        rows = [_serialize_product(p) for p in items]
        return jsonify({"ok": True, "total": total, "data": rows, "page": page, "size": page_size})
    finally:
        db.close()


@app.route("/api/pool/<int:pid>", methods=["DELETE"])
def api_pool_delete(pid):
    db = get_session()
    try:
        p = db.query(Product).get(pid)
        if p:
            db.delete(p)
            db.commit()
            return jsonify({"ok": True})
        return jsonify({"ok": False, "msg": "不存在"}), 404
    finally:
        db.close()


@app.route("/api/pool/batch_markup", methods=["POST"])
def api_pool_batch_markup():
    """批量设置加价率"""
    data = request.get_json() or {}
    ids = data.get("ids", [])
    rate = float(data.get("markup_rate", 0.2))
    db = get_session()
    try:
        for pid in ids:
            p = db.query(Product).get(pid)
            if p and p.purchase_price > 0:
                p.markup_rate = rate
                p.sale_price = round(p.purchase_price * (1 + rate), 2)
                p.profit_margin = round(
                    (p.sale_price - p.purchase_price) / p.sale_price * 100, 2)
        db.commit()
        return jsonify({"ok": True})
    finally:
        db.close()


def _serialize_product(p: Product) -> dict:
    return {
        "id": p.id,
        "ddk_goods_id": p.ddk_goods_id,
        "title": p.title,
        "purchase_price": p.purchase_price,
        "origin_price": p.origin_price,
        "sale_price": p.sale_price,
        "markup_rate": p.markup_rate,
        "profit_margin": p.profit_margin,
        "sales_count": p.sales_count,
        "goods_image": p.goods_image,
        "status": p.status,
        "pdd_goods_id": p.pdd_goods_id,
        "shop_category_id": p.shop_category_id,
        "shop_category_name": p.shop_category_name,
        "listed_at": p.listed_at.strftime("%Y-%m-%d %H:%M:%S") if p.listed_at else None,
        "listed_sales": p.listed_sales,
        "created_at": p.created_at.strftime("%Y-%m-%d %H:%M:%S"),
    }


# ---------- 店铺类目 ----------
@app.route("/api/shop_categories")
def api_shop_categories():
    """拉取店铺所有可发布类目（Mock 模式自动用第一个店铺 token，真实模式同理）"""
    if MOCK_MODE:
        token = "mock_token"
    else:
        shop = get_active_shop()
        token = shop.access_token if shop else None
    if not token:
        return jsonify({"ok": False, "msg": "未绑定拼多多店铺"}), 401
    try:
        cats = pdd.fetch_all_shop_categories(access_token=token)
        children_ids = {c["parent_cat_id"] for c in cats}
        leafs = [c for c in cats if c["cat_id"] not in children_ids]
        return jsonify({"ok": True, "data": cats, "leaf_categories": leafs})
    except PDDError as e:
        return jsonify({"ok": False, "msg": str(e)})


@app.route("/api/pool/<int:pid>/set_category", methods=["POST"])
def api_pool_set_category(pid):
    """为单个商品设置店铺类目（真实上架前必须填）"""
    data = request.get_json() or {}
    shop_cat_id = str(data.get("shop_category_id", ""))
    shop_cat_name = data.get("shop_category_name", "")
    if not shop_cat_id:
        return jsonify({"ok": False, "msg": "类目ID不能为空"}), 400
    db = get_session()
    try:
        p = db.query(Product).get(pid)
        if not p:
            return jsonify({"ok": False, "msg": "商品不存在"}), 404
        p.shop_category_id = shop_cat_id
        p.shop_category_name = shop_cat_name
        db.commit()
        return jsonify({"ok": True})
    finally:
        db.close()


# ---------- 上架 ----------
@app.route("/api/launch", methods=["POST"])
def api_launch():
    """批量上架到拼多多（每行商品可对应不同店铺 —— 账号多店铺视角）"""
    data = request.get_json() or {}
    publish_now = data.get("publish_now", True)
    markup_rate_override = data.get("markup_rate")
    # 🆕 新格式：每行 {product_id, shop_id} —— 每行可不同店铺
    launch_plan = data.get("launch_plan")
    # 兼容旧格式：ids=[1,2,3]
    if launch_plan:
        plan_items = launch_plan
    else:
        ids = data.get("ids", [])
        plan_items = [{"product_id": pid, "shop_id": None} for pid in ids]

    db = get_session()
    results = []
    try:
        for item in plan_items:
            pid = item["product_id"]
            target_shop_id = item.get("shop_id")
            p = db.query(Product).get(pid)
            if not p:
                results.append({"id": pid, "ok": False, "msg": "商品不存在"})
                continue
            if p.status in ("listing", "listed"):
                results.append({"id": pid, "ok": False, "msg": "已在架/上架中"})
                continue

            # 🆕 确定用哪个店铺的 token（优先该行指定的 → 回退到活跃店铺 → Mock token）
            shop_token = None
            if target_shop_id:
                shop = db.query(PddShop).filter(PddShop.id == target_shop_id, PddShop.owner_id == session.get("user_id")).first()
                if shop and shop.access_token:
                    shop_token = shop.access_token
                elif shop and shop.cookies_json:
                    shop_token = f"cookies:{shop.cookies_json}"
            if not shop_token:
                active_shop = db.query(PddShop).filter(PddShop.owner_id == session.get("user_id")).first()
                if active_shop and active_shop.access_token:
                    shop_token = active_shop.access_token
            if not shop_token:
                shop_token = get_active_token().access_token if get_active_token() else "mock_token"

            if markup_rate_override is not None:
                p.markup_rate = float(markup_rate_override)
                p.sale_price = round(p.purchase_price * (1 + p.markup_rate), 2)
                p.profit_margin = round((p.sale_price - p.purchase_price) / p.sale_price * 100, 1) if p.sale_price > 0 else 0

            if not p.shop_category_id:
                results.append({"id": pid, "ok": False, "msg": "未设置店铺类目"})
                continue

            # 🆕 标记上架目标店铺（记录在 product 里，方便后续查重/统计）
            if target_shop_id:
                p.launch_target_shop_id = str(target_shop_id)

            try:
                goods_id = None  # 🆕 兜底，避免 UnboundLocalError
                if MOCK_MODE:
                    import secrets as _s
                    goods_id = f"mock_{_s.token_hex(10)}"
                    p.pdd_goods_id = goods_id
                else:
                    payload = _build_goods_payload(p, publish_now, shop_token)
                    resp = pdd.add_goods(payload, access_token=shop_token)
                    goods_id = resp.get("goods_id") or resp.get("list_id")
                    p.pdd_goods_id = str(goods_id) if goods_id else ""

                p.status = "listed" if (publish_now and goods_id) else "draft"
                if publish_now and goods_id:
                    p.listed_at = datetime.datetime.now()
                db.commit()
                results.append({"id": pid, "ok": True, "pdd_goods_id": p.pdd_goods_id,
                                "shop_id": target_shop_id})
            except PDDError as e:
                p.status = "off_failed"
                db.commit()
                log.error(f"上架失败 pid={pid}: {e}")
                results.append({"id": pid, "ok": False, "msg": str(e)})

        return jsonify({"ok": True, "results": results})
    finally:
        db.close()


def _build_goods_payload(p: Product, publish_now: bool, access_token: str) -> dict:
    """
    把选品池 Product 拼成 pdd.goods.add 需要的 payload

    使用店铺真实类目（shop_category_id）+ 自动生成类目属性模板（build_default_properties）
    这是真实上架能否通过拼多多校验的关键。
    """
    # 1. 自动生成类目属性 —— 根据店铺类目模板自动填好必填项
    try:
        props_json = pdd.build_default_properties(
            category_id=int(p.shop_category_id),
            access_token=access_token,
        )
    except Exception as e:
        log.warning(f"生成属性模板失败 pid={p.id}: {e}，使用兜底值")
        props_json = json.dumps([{"ref_pid": 1000, "value": "自动上架"}], ensure_ascii=False)

    # 2. SKU 列表（单位：分）
    sku_list = [{
        "price": str(int(round(p.sale_price * 100))),
        "quantity": 100,
        "spec_name_list": [{"spec_name": "默认规格"}],
        "outer_id": f"AUTO-{p.id}",
    }]

    # 3. 轮播图（多多进宝返回的gallery_images，首图必须是image_url）
    carousel = json.loads(p.gallery_images) if p.gallery_images else []
    if p.goods_image and p.goods_image not in carousel:
        carousel.insert(0, p.goods_image)

    # 4. 详情描述（拼多多要求 HTML 格式）
    desc_html = (
        f'<div style="padding:12px">'
        f'<h3 style="margin:0 0 8px">{p.title}</h3>'
        f'<p>上架来源：自动选品 · 多多进宝 {p.ddk_goods_id}</p>'
        f'</div>'
    )

    return {
        "goods_name": p.title,
        "category_id": int(p.shop_category_id),
        "goods_desc": desc_html,
        "image_url": p.goods_image,
        "carousel_gallery": json.dumps(carousel[:9], ensure_ascii=False),
        "sku_list": json.dumps(sku_list, ensure_ascii=False),
        "is_onsale": 1 if publish_now else 0,
        "goods_properties": props_json,
        "template_id": 0,
    }


# ---------- 看板统计 ----------
@app.route("/api/dashboard/stats")
def api_dashboard_stats():
    token = get_active_token()
    db = get_session()
    try:
        today = datetime.date.today()
        start_ts = int(time.mktime(today.timetuple()))
        end_ts = start_ts + 86400

        # 选品池/上架统计
        total_pool = db.query(Product).count()
        total_listed = db.query(Product).filter(Product.status == "listed").count()
        total_pending = db.query(Product).filter(Product.status.in_(["pending", "draft", "listing"])).count()
        total_failed = db.query(Product).filter(Product.status == "off_failed").count()

        # 本地订单统计
        today_orders = db.query(ShopOrder).filter(
            ShopOrder.pay_time >= datetime.datetime.fromtimestamp(start_ts)).count()
        today_amount_row = db.query(
            ShopOrder).filter(
            ShopOrder.pay_time >= datetime.datetime.fromtimestamp(start_ts))\
            .with_entities(func.coalesce(func.sum(ShopOrder.pay_amount), 0)).first()
        today_amount = float(today_amount_row[0] or 0)
        total_sales_row = db.query(
            func.coalesce(func.sum(ShopOrder.pay_amount), 0)).first()
        total_sales = float(total_sales_row[0] or 0)
        total_orders = db.query(ShopOrder).count()

        stats = {
            "pool_total": total_pool,
            "listed_total": total_listed,
            "pending_total": total_pending,
            "failed_total": total_failed,
            "today_orders": today_orders,
            "today_amount": round(today_amount, 2),
            "total_orders": total_orders,
            "total_sales": round(total_sales, 2),
        }
        return jsonify({"ok": True, "data": stats})
    finally:
        db.close()


@app.route("/api/dashboard/trend")
def api_dashboard_trend():
    """最近7天销售趋势"""
    db = get_session()
    try:
        days = []
        for i in range(6, -1, -1):
            d = datetime.date.today() - datetime.timedelta(days=i)
            start = datetime.datetime.combine(d, datetime.time(0, 0, 0))
            end = start + datetime.timedelta(days=1)

            orders = db.query(ShopOrder).filter(
                ShopOrder.pay_time >= start, ShopOrder.pay_time < end).all()
            amount = sum(o.pay_amount for o in orders if o.pay_amount)
            days.append({"date": d.strftime("%m-%d"), "orders": len(orders), "amount": round(amount, 2)})
        return jsonify({"ok": True, "data": days})
    finally:
        db.close()


# ---------- 订单同步 ----------
@app.route("/api/sync_orders", methods=["POST"])
def api_sync_orders():
    """从拼多多拉取订单"""
    token = get_active_token()
    if not token:
        return jsonify({"ok": False, "msg": "未授权"}), 401
    data = request.get_json() or {}
    days = int(data.get("days", 7) or 7)
    db = get_session()
    try:
        end_date = datetime.date.today()
        start_date = end_date - datetime.timedelta(days=days)
        all_saved = []
        for page in range(1, 10):  # 最多翻10页
            resp = pdd.list_orders(
                page=page, page_size=100,
                start_date=start_date.strftime("%Y-%m-%d"),
                end_date=end_date.strftime("%Y-%m-%d"),
                access_token=token.access_token,
            )
            orders = resp.get("orders", []) or resp.get("order_list", []) or []
            if not orders:
                break
            for o in orders:
                order_sn = str(o.get("order_sn", ""))
                if not order_sn:
                    continue
                status_map = {1: "待付款", 2: "待发货", 3: "已发货", 4: "已签收", 5: "已取消"}
                existing = db.query(ShopOrder).filter(ShopOrder.order_sn == order_sn).first()
                pay_time = None
                pt = o.get("pay_time")
                if pt:
                    pay_time = datetime.datetime.fromtimestamp(int(pt))
                confirm_time = None
                ct = o.get("confirm_time")
                if ct:
                    confirm_time = datetime.datetime.fromtimestamp(int(ct))

                goods_list = o.get("goods", []) or []
                goods_name = goods_list[0].get("goods_name", "") if goods_list else ""
                goods_id = str(goods_list[0].get("goods_id", "")) if goods_list else ""

                order = existing or ShopOrder(order_sn=order_sn)
                order.goods_id = goods_id
                order.goods_name = goods_name
                order.quantity = int(o.get("goods_count", 1))
                order.pay_amount = float(o.get("pay_amount", 0)) / 100  # 分→元
                order.goods_price = float(o.get("goods_price", 0)) / 100
                order.order_status = int(o.get("order_status", 0))
                order.order_status_str = status_map.get(order.order_status, "未知")
                order.customer_name = o.get("receiver_name", "")
                order.customer_mobile = o.get("receiver_phone", "")
                order.address = f"{o.get('receiver_address', '')}"
                order.pay_time = pay_time
                order.confirm_time = confirm_time
                if not existing:
                    db.add(order)
                all_saved.append(order_sn)
            if len(orders) < 100:
                break
        db.commit()
        return jsonify({"ok": True, "synced": len(all_saved)})
    except PDDError as e:
        return jsonify({"ok": False, "msg": str(e)}), 500
    finally:
        db.close()


@app.route("/api/orders")
def api_orders_list():
    """本地订单列表"""
    db = get_session()
    try:
        page = int(request.args.get("page", 1))
        size = int(request.args.get("size", 20))
        q = request.args.get("q", "").strip()
        status = request.args.get("status", "")

        query = db.query(ShopOrder)
        if q:
            query = query.filter(
                db.or_(ShopOrder.order_sn.contains(q), ShopOrder.goods_name.contains(q)))
        if status:
            query = query.filter(ShopOrder.order_status == int(status))

        total = query.count()
        items = query.order_by(ShopOrder.created_at.desc())\
                     .offset((page - 1) * size).limit(size).all()
        rows = []
        for o in items:
            rows.append({
                "id": o.id, "order_sn": o.order_sn, "goods_name": o.goods_name,
                "quantity": o.quantity, "pay_amount": o.pay_amount,
                "order_status": o.order_status, "order_status_str": o.order_status_str,
                "customer_name": o.customer_name,
                "pay_time": o.pay_time.strftime("%Y-%m-%d %H:%M:%S") if o.pay_time else None,
            })
        return jsonify({"ok": True, "total": total, "data": rows})
    finally:
        db.close()


# ============ 启动 ============
# ---------- 任务日志 + 日统计 ----------
@app.route("/api/task_logs")
def api_task_logs():
    """任务日志列表"""
    db = get_session()
    try:
        logs = db.query(TaskLog).order_by(TaskLog.created_at.desc()).limit(100).all()
        return jsonify({"ok": True, "data": [{
            "id": l.id, "task_type": l.task_type, "status": l.status,
            "message": (l.message or "")[:200],
            "created_at": l.created_at.strftime("%Y-%m-%d %H:%M") if l.created_at else "",
        } for l in logs]})
    except Exception as e:
        return jsonify({"ok": True, "data": [], "mock": str(e)})
    finally:
        db.close()


@app.route("/api/daily_stats")
def api_daily_stats():
    """运营日统计（Mock 兜底）"""
    db = get_session()
    try:
        stats = db.query(DailyStats).order_by(DailyStats.stat_date.desc()).limit(30).all()
        if stats:
            return jsonify({"ok": True, "data": [{
                "date": s.stat_date.strftime("%Y-%m-%d") if isinstance(s.stat_date, datetime.datetime) else str(s.stat_date),
                "total_products": s.total_products or 0,
                "new_orders": s.new_orders or 0,
                "gmv": float(s.gmv or 0),
                "profit": float(s.profit or 0),
            } for s in stats]})
    except Exception:
        pass
    # Mock 兜底数据
    import random
    data = []
    today = datetime.date.today()
    for i in range(7):
        d = today - datetime.timedelta(days=i)
        data.append({
            "date": d.strftime("%Y-%m-%d"),
            "total_products": random.randint(20, 50),
            "new_orders": random.randint(5, 30),
            "gmv": round(random.uniform(200, 2000), 2),
            "profit": round(random.uniform(40, 400), 2),
        })
    return jsonify({"ok": True, "data": data})


def create_app():
    init_db()
    # 仅本地开发（AUTO_SCHEDULER=true）才在 Web 进程里跑调度器
    # 生产环境：调度器独立进程 run_scheduler.py 或 外部 Cron 触发
    if os.getenv("AUTO_SCHEDULER", "").lower() == "true":
        try:
            from scheduler import start_scheduler
            start_scheduler()
            log.info("调度器已随 Web 进程自动启动（AUTO_SCHEDULER=true）")
        except Exception as e:
            log.warning(f"调度器启动失败（不影响Web服务）: {e}")
    else:
        log.info("调度器未在 Web 进程中启动，请独立运行 run_scheduler.py 或配置外部 Cron")
    return app


if __name__ == "__main__":
    init_db()
    log.info("=" * 60)
    log.info(f"拼多多自动上架平台启动: http://{FLASK_HOST}:{FLASK_PORT}")
    log.info("首次使用请先访问 /login 完成拼多多店铺OAuth授权")
    log.info("=" * 60)
    app.run(host=FLASK_HOST, port=FLASK_PORT, debug=FLASK_DEBUG)
