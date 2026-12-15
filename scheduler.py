"""
定时任务调度器 — 基于 APScheduler

默认调度:
  1) 每天 09:00 / 14:00 / 19:00 检查选品池里的 pending 商品，自动上架（每日上限 DAILY_LIMIT）
  2) 每隔 30 分钟扫描 listed 商品，超过 AUTO_OFFSHELF_DAYS 天无销量则自动下架
  3) 每天 02:00 从拼多多同步最近7天订单
  4) 每天 08:00 检查 access_token 是否即将过期，自动刷新

重要：调度器在 Flask app 的 create_app() 里通过 BackgroundScheduler 启动，
      不会阻塞 Flask 主进程（会在单独线程里跑）。
"""
import datetime
from apscheduler.schedulers.background import BackgroundScheduler

from config import ListingConfig
from db.database import get_session
from db.models import Product, ShopToken
from api import pdd_client as pdd
from utils.logger import log


_scheduler: BackgroundScheduler | None = None


def _get_active_token() -> ShopToken | None:
    db = get_session()
    try:
        return db.query(ShopToken).filter(ShopToken.is_active == True).first()
    finally:
        db.close()


def run_scheduled_listing():
    """定时自动上架 —— 从选品池挑 pending 商品上架，控制每日上限和间隔"""
    token = _get_active_token()
    if not token:
        log.warning("[SCHEDULE] 未授权店铺，跳过定时上架")
        return

    db = get_session()
    try:
        # 今日已上架数量
        today_start = datetime.datetime.combine(datetime.date.today(), datetime.time(0, 0, 0))
        listed_today = db.query(Product).filter(
            Product.status == "listed",
            Product.listed_at >= today_start,
        ).count()

        remaining = ListingConfig.DAILY_LIMIT - listed_today
        if remaining <= 0:
            log.info(f"[SCHEDULE] 今日已上架 {listed_today} 件，达到每日上限")
            return

        # 挑待上架商品（⚠️ 必须有店铺类目ID才能上架）
        candidates = db.query(Product).filter(
            Product.status.in_(["pending", "draft", "off_failed"]),
            Product.sale_price >= ListingConfig.PRICE_MIN,
            Product.sale_price <= ListingConfig.PRICE_MAX,
            Product.shop_category_id != "",   # ← 没设店铺类目的不自动上架
        ).order_by(Product.created_at.asc()).limit(remaining).all()

        if not candidates:
            log.info("[SCHEDULE] 没有符合条件的待上架商品（提示：需先在定价页为商品选择店铺类目）")
            return

        success, fail = 0, 0
        for p in candidates:
            try:
                # 自动生成类目属性模板（真实上架必填）
                props_json = pdd.build_default_properties(
                    category_id=int(p.shop_category_id),
                    access_token=token.access_token,
                )
                sku_list = [{
                    "price": str(int(round(p.sale_price * 100))),
                    "quantity": 100,
                    "spec_name_list": [{"spec_name": "默认规格"}],
                    "outer_id": f"AUTO-{p.id}",
                }]
                payload = {
                    "goods_name": p.title,
                    "category_id": int(p.shop_category_id),  # ← 店铺真实类目
                    "goods_desc": f"<div><h3>{p.title}</h3><p>自动定时上架</p></div>",
                    "image_url": p.goods_image,
                    "carousel_gallery": '[]',
                    "sku_list": sku_list,
                    "is_onsale": 1,
                    "goods_properties": props_json,
                    "template_id": 0,
                }
                resp = pdd.add_goods(payload, access_token=token.access_token)
                gid = resp.get("goods_id") or resp.get("list_id")
                p.pdd_goods_id = str(gid) if gid else ""
                p.status = "listed"
                p.listed_at = datetime.datetime.now()
                db.commit()
                success += 1
                log.info(f"[SCHEDULE] 上架成功 pid={p.id} goods_id={gid}")
            except Exception as e:
                fail += 1
                p.status = "off_failed"
                db.commit()
                log.error(f"[SCHEDULE] 上架失败 pid={p.id}: {e}")

            # 上架间隔（避免风控）
            import time
            time.sleep(min(ListingConfig.INTERVAL_SECONDS, 60))  # 首轮回填保护上限60秒

        log.info(f"[SCHEDULE] 定时上架完成 成功={success} 失败={fail}")
    finally:
        db.close()


def run_auto_offshelf():
    """自动下架 —— 超过 N 天销量为 0 的 listed 商品"""
    token = _get_active_token()
    if not token:
        return
    db = get_session()
    try:
        cutoff = datetime.datetime.now() - datetime.timedelta(days=ListingConfig.AUTO_OFFSHELF_DAYS)
        stale = db.query(Product).filter(
            Product.status == "listed",
            Product.listed_at <= cutoff,
            Product.listed_sales == 0,
        ).all()
        for p in stale:
            try:
                if p.pdd_goods_id:
                    pdd.set_sale_status(p.pdd_goods_id, is_on_sale=False,
                                        access_token=token.access_token)
                p.status = "off_shelf"
                db.commit()
                log.info(f"[SCHEDULE] 自动下架 pid={p.id} 上架已{ListingConfig.AUTO_OFFSHELF_DAYS}天无销量")
            except Exception as e:
                log.error(f"[SCHEDULE] 下架失败 pid={p.id}: {e}")
    finally:
        db.close()


def run_sync_orders():
    """每日订单同步"""
    token = _get_active_token()
    if not token:
        return
    log.info("[SCHEDULE] 开始同步订单...")
    # 这里直接调用 Flask app 里的 api_sync_orders 逻辑（简化版）
    try:
        end_date = datetime.date.today()
        start_date = end_date - datetime.timedelta(days=7)
        page = 1
        while True:
            resp = pdd.list_orders(
                page=page, page_size=100,
                start_date=start_date.strftime("%Y-%m-%d"),
                end_date=end_date.strftime("%Y-%m-%d"),
                access_token=token.access_token,
            )
            orders = resp.get("orders", []) or resp.get("order_list", []) or []
            if not orders:
                break
            page += 1
            if len(orders) < 100:
                break
        log.info(f"[SCHEDULE] 订单同步完成，共扫描 {page - 1} 页")
    except Exception as e:
        log.error(f"[SCHEDULE] 订单同步失败: {e}")


def run_token_check():
    """检查 access_token 过期并自动刷新"""
    db = get_session()
    try:
        tokens = db.query(ShopToken).filter(ShopToken.is_active == True).all()
        for t in tokens:
            if t.expires_at and (t.expires_at - datetime.datetime.now()).total_seconds() < 86400:
                if t.refresh_token:
                    try:
                        resp = pdd.refresh_access_token(t.refresh_token)
                        t.access_token = resp.get("access_token", t.access_token)
                        if resp.get("refresh_token"):
                            t.refresh_token = resp["refresh_token"]
                        db.commit()
                        log.info(f"[SCHEDULE] token 已自动刷新 shop={t.shop_name}")
                    except Exception as e:
                        log.error(f"[SCHEDULE] token 刷新失败: {e}")
    finally:
        db.close()


def start_scheduler():
    """启动调度器（在 Flask app 启动时调用）"""
    global _scheduler
    if _scheduler and _scheduler.running:
        return

    _scheduler = BackgroundScheduler(daemon=True, timezone="Asia/Shanghai")

    # 每日定时上架
    for t in ListingConfig.DAILY_SCHEDULE_TIMES:
        _scheduler.add_job(run_scheduled_listing, "cron",
                           hour=int(t.split(":")[0]), minute=int(t.split(":")[1]),
                           id=f"auto_listing_{t}")

    # 自动下架（每30分钟扫一次）
    _scheduler.add_job(run_auto_offshelf, "interval", minutes=30, id="auto_offshelf")

    # 每日订单同步（凌晨2点）
    _scheduler.add_job(run_sync_orders, "cron", hour=2, minute=0, id="sync_orders")

    # token 检查（每天8点）
    _scheduler.add_job(run_token_check, "cron", hour=8, minute=0, id="token_check")

    _scheduler.start()
    log.info("=" * 40)
    log.info("APScheduler 已启动，当前任务列表:")
    for job in _scheduler.get_jobs():
        log.info(f"  - {job.id} → {job.trigger}")
    log.info("=" * 40)


def stop_scheduler():
    global _scheduler
    if _scheduler and _scheduler.running:
        _scheduler.shutdown(wait=False)
