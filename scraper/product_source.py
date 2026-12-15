"""
商品数据源模块

策略:
  - mock:   模拟数据（默认，无需真实API）
  - pdd:    从拼多多开放平台获取热门商品
  - 1688:   从1688爬取（需反爬）
  - local:  本地CSV文件

所有策略输出统一的 ProductSchema 字典，方便下游处理。
"""
import random
from typing import List, Dict, Any

# ============ Mock 数据 ============
MOCK_CATEGORIES = [
    {"cat_id": 1001, "cat_name": "家居用品", "icon": "🏠"},
    {"cat_id": 1002, "cat_name": "数码配件", "icon": "📱"},
    {"cat_id": 1003, "cat_name": "服装鞋帽", "icon": "👕"},
    {"cat_id": 1004, "cat_name": "美妆个护", "icon": "💄"},
    {"cat_id": 1005, "cat_name": "食品饮料", "icon": "🍜"},
    {"cat_id": 1006, "cat_name": "母婴玩具", "icon": "🍼"},
    {"cat_id": 1007, "cat_name": "运动户外", "icon": "⚽"},
    {"cat_id": 1008, "cat_name": "汽车用品", "icon": "🚗"},
]

MOCK_TITLES_BY_CAT = {
    1001: ["懒人沙发", "收纳箱抽屉式", "保温水壶大容量", "厨房置物架壁挂", "LED台灯护眼", "床上书桌折叠"],
    1002: ["手机壳iPhone15", "数据线Type-C快充", "蓝牙耳机入耳式", "充电宝20000mAh", "笔记本支架", "无线充电器"],
    1003: ["纯棉T恤男", "连衣裙夏季", "运动鞋跑步", "牛仔裤直筒", "羽绒服轻薄", "棒球帽男女"],
    1004: ["面膜补水保湿", "洗面奶氨基酸", "口红哑光", "洗发水控油", "身体乳美白", "牙膏薄荷"],
    1005: ["坚果礼盒每日", "方便面整箱", "牛奶纯牛奶", "茶叶龙井", "咖啡速溶", "巧克力零食"],
    1006: ["婴儿奶粉1段", "纸尿裤超薄", "儿童绘本3岁", "积木玩具益智", "学步鞋软底", "奶瓶宽口径"],
    1007: ["瑜伽垫加厚", "跳绳计数", "篮球7号", "羽毛球拍", "登山杖碳素", "泳镜防雾"],
    1008: ["车载手机支架", "行车记录仪", "汽车坐垫四季", "车载香薰", "灭火器便携", "遮阳挡前挡"],
}


def get_categories() -> List[Dict[str, Any]]:
    """获取所有商品类目"""
    return MOCK_CATEGORIES.copy()


def fetch_hot_products(cat_id: int, sort_by: str = "sales", limit: int = 30) -> List[Dict[str, Any]]:
    """
    按类目获取热门商品列表（Mock版本）
    sort_by: sales(销量) | price(价格) | new(新品)
    """
    titles = MOCK_TITLES_BY_CAT.get(cat_id, ["热门商品", "热销好物", "爆款推荐"])
    products = []

    for i in range(limit):
        title_base = random.choice(titles)
        purchase_price = round(random.uniform(5, 180), 2)
        products.append({
            "source": "mock",
            "source_url": f"https://mobile.yangkeduo.com/goods.html?goods_id={random.randint(10000000, 99999999)}",
            "source_product_id": str(random.randint(10000000, 99999999)),
            "category_id": cat_id,
            "title": f"{title_base} 爆款特惠 {random.randint(100,9999)}",
            "purchase_price": purchase_price,
            "sales_count": random.randint(100, 50000),
            "review_count": random.randint(10, 5000),
            "is_new": random.random() < 0.2,
            "image_url": f"https://picsum.photos/seed/{random.randint(1,9999)}/400/400",
        })

    # 排序
    if sort_by == "sales":
        products.sort(key=lambda x: x["sales_count"], reverse=True)
    elif sort_by == "price_asc":
        products.sort(key=lambda x: x["purchase_price"])
    elif sort_by == "price_desc":
        products.sort(key=lambda x: x["purchase_price"], reverse=True)
    elif sort_by == "new":
        products.sort(key=lambda x: x["is_new"], reverse=True)

    return products
