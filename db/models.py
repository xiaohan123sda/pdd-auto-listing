"""数据库模型"""
from datetime import datetime, date
from sqlalchemy import Column, Integer, String, Float, DateTime, Text, Date, Boolean, UniqueConstraint
from db.database import Base


# ============ 🆕 本地平台用户 ============
class User(Base):
    """上架助手平台自己的登录账号"""
    __tablename__ = "users"

    id = Column(Integer, primary_key=True)
    username = Column(String(50), unique=True, nullable=False, index=True)
    password_hash = Column(String(200), nullable=False, comment="werkzeug generate_password_hash")
    display_name = Column(String(50), default="")
    is_active = Column(Boolean, default=True)
    is_admin = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.now)
    last_login_at = Column(DateTime, nullable=True)


# ============ 🆕 拼多多店铺绑定 ============
class PddShop(Base):
    """用户绑定的多个拼多多店铺（可账号密码自动登录拿cookie）"""
    __tablename__ = "pdd_shops"

    id = Column(Integer, primary_key=True)
    owner_id = Column(Integer, nullable=False, comment="归属用户ID")

    # 基础信息
    shop_name = Column(String(200), default="", comment="店铺名称（可填任意识别名）")
    pdd_shop_no = Column(String(50), default="", comment="拼多多店铺号（pdd开头，可选）")

    # 登录凭证（加密存储）
    login_phone = Column(String(30), default="", comment="商家后台登录手机号")
    login_password = Column(String(200), default="", comment="AES加密后的密码")

    # 自动登录拿 cookie 后的凭据
    cookies_json = Column(Text, default="", comment="自动登录成功后保存的 cookies JSON")
    access_token = Column(String(500), default="", comment="开放平台 access_token")
    refresh_token = Column(String(500), default="")
    token_expires_at = Column(DateTime, nullable=True)

    # 状态
    is_active = Column(Boolean, default=False, comment="是否为当前活跃店铺")
    is_verified = Column(Boolean, default=False, comment="是否已成功登录验证过")
    login_method = Column(String(20), default="cookies", comment="cookies / oauth / none")
    last_login_at = Column(DateTime, nullable=True)

    # 统计
    total_products = Column(Integer, default=0)
    total_orders = Column(Integer, default=0)

    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)


# ============ 授权Token（兼容旧逻辑） ============
class ShopToken(Base):
    """店铺授权令牌（OAuth授权后保存，逐步被 PddShop 取代）"""
    __tablename__ = "shop_token"

    id = Column(Integer, primary_key=True)
    shop_name = Column(String(200), default="", comment="店铺名称（授权后可回填）")
    pdd_duo_id = Column(String(50), unique=True, comment="拼多多店铺唯一标识")
    access_token = Column(String(500), nullable=False)
    refresh_token = Column(String(500), default="")
    expires_at = Column(DateTime, nullable=True, comment="access_token 过期时间")
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)


# ============ 选品商品池 ============
class Product(Base):
    """选品池中的商品"""
    __tablename__ = "products"

    id = Column(Integer, primary_key=True, autoincrement=True)
    # 多多进宝原始信息
    ddk_goods_id = Column(String(100), default="", comment="多多进宝商品ID")
    source = Column(String(20), default="ddk", comment="来源: ddk/pdd/1688/manual")
    source_url = Column(String(500), default="")
    purchase_price = Column(Float, default=0, comment="拿货价（多多进宝券后价或供应商报价）")
    origin_price = Column(Float, default=0, comment="原标价")
    ddk_coupon_discount = Column(Float, default=0, comment="优惠券金额")
    ddk_promotion_rate = Column(Float, default=0, comment="佣金比例 %")

    # 选品原始信息
    title = Column(String(300), default="")
    category_id = Column(String(50), default="")
    category_name = Column(String(100), default="")
    sales_count = Column(Integer, default=0, comment="参考销量")
    goods_image = Column(String(500), default="", comment="首图URL")
    gallery_images = Column(Text, default="[]", comment="轮播图JSON")
    min_group_price = Column(Float, default=0, comment="多多进宝拼单价")

    # 运营配置
    markup_rate = Column(Float, default=0, comment="加价率")
    sale_price = Column(Float, default=0, comment="计划售价")
    profit_margin = Column(Float, default=0, comment="利润率 %")
    selected = Column(Boolean, default=False, comment="已选中待上架")

    # ⚠️ 店铺类目ID（上架必填！多多进宝cat_id ≠ 店铺cat_id，用户需要手动选）
    shop_category_id = Column(String(50), default="", comment="店铺可发布类目ID（真实上架必填）")
    shop_category_name = Column(String(100), default="", comment="店铺类目名称")
    # 🆕 多店铺关联：该商品上架到了哪个店铺（Product 是跨店铺共享的，每次 launch 记录目标店铺）
    launch_target_shop_id = Column(String(50), default="", comment="目标 PddShop.id")
    launch_target_shop_name = Column(String(200), default="", comment="目标店铺名（冗余）")

    # 上架后拼多多侧信息
    pdd_goods_id = Column(String(100), default="")
    status = Column(String(20), default="pending",
                    comment="pending(待上架)/listing(上架中)/listed(已上架)/off_failed(上架失败)/off_shelf(已下架)")
    listed_at = Column(DateTime, nullable=True)
    listed_sales = Column(Integer, default=0, comment="已上架后的店铺销量")

    remark = Column(String(500), default="")
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)


# ============ 订单（店铺侧，定时同步） ============
class ShopOrder(Base):
    """店铺订单快照，定时从拼多多拉取"""
    __tablename__ = "shop_orders"

    id = Column(Integer, primary_key=True, autoincrement=True)
    order_sn = Column(String(50), unique=True, comment="订单号")
    goods_id = Column(String(100), default="")
    goods_name = Column(String(300), default="")
    quantity = Column(Integer, default=0)
    pay_amount = Column(Float, default=0, comment="实付金额")
    goods_price = Column(Float, default=0, comment="商品单价")
    order_status = Column(Integer, default=0, comment="1待付款2待发货3已发货4已签收5已取消")
    order_status_str = Column(String(30), default="")
    customer_name = Column(String(100), default="")
    customer_mobile = Column(String(50), default="")
    address = Column(String(500), default="")
    pay_time = Column(DateTime, nullable=True)
    confirm_time = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.now)


# ============ 上架任务日志 ============
class TaskLog(Base):
    __tablename__ = "task_logs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    task_type = Column(String(50), nullable=False)
    status = Column(String(20), default="running")
    start_time = Column(DateTime, default=datetime.now)
    end_time = Column(DateTime, nullable=True)
    detail = Column(Text, default="")


class DailyStats(Base):
    __tablename__ = "daily_stats"
    id = Column(Integer, primary_key=True, autoincrement=True)
    stat_date = Column(Date, default=date.today, unique=True)
    listed_count = Column(Integer, default=0)
    failed_count = Column(Integer, default=0)
    off_shelf_count = Column(Integer, default=0)
    sales_amount = Column(Float, default=0, comment="当日销售额")
    order_count = Column(Integer, default=0, comment="当日订单数")
