"""
拼多多开放平台 — 真实 API 客户端

覆盖接口：
  【授权】   OAuth 授权URL生成、code 换 access_token
  【选品】   pdd.ddk.goods.search（多多进宝选品，可按类目/销量排序）
  【店铺类目】pdd.goods.authorization.cats
  【商品CRUD】pdd.goods.add / pdd.goods.list_commit / pdd.goods.sale.status.set / pdd.goods.list.get / pdd.goods.detail.get
  【SKU】    pdd.goods.sku.price.update / pdd.goods.quantity.update
  【订单】    pdd.order.list.get / pdd.order.detail.get

签名规则：所有参数 key 字母序排序 → 拼接 key+value → 前后加 client_secret → MD5 大写
"""
import time
import hashlib
import json
import requests
from typing import Optional, Dict, Any, List, Tuple
from urllib.parse import urlencode
from config import (
    PDD_CLIENT_ID, PDD_CLIENT_SECRET, PDD_ACCESS_TOKEN,
    PDD_API_BASE, PDD_OAUTH_URL, PDD_TOKEN_URL, OAUTH_REDIRECT_URI,
    MOCK_MODE,
)
from utils.logger import log
from api import mock_data as _mock


# ============ 基础请求封装 ============
class PDDError(Exception):
    def __init__(self, code, msg):
        self.code = code
        self.msg = msg
        super().__init__(f"[{code}] {msg}")


def _sign(client_secret: str, params: Dict[str, Any]) -> str:
    """拼多多标准签名"""
    sorted_keys = sorted(params.keys())
    raw = client_secret
    for k in sorted_keys:
        raw += f"{k}{params[k]}"
    raw += client_secret
    return hashlib.md5(raw.encode("utf-8")).hexdigest().upper()


def pdd_request(api_name: str, params: Optional[Dict[str, Any]] = None,
                access_token: str = "",
                client_id: str = PDD_CLIENT_ID,
                client_secret: str = PDD_CLIENT_SECRET,
                timeout: int = 20) -> Dict[str, Any]:
    """
    通用拼多多开放平台请求
    返回接口的 response 体（已解包 response key）
    失败抛 PDDError
    """
    params = dict(params) if params else {}
    params.update({
        "type": api_name,
        "client_id": client_id,
        "timestamp": int(time.time()),
        "data_type": "JSON",
    })
    if access_token:
        params["access_token"] = access_token
    params["sign"] = _sign(client_secret, params)

    try:
        resp = requests.get(f"{PDD_API_BASE}/api", params=params, timeout=timeout)
        resp.raise_for_status()
        body = resp.json()
    except requests.HTTPError as e:
        log.error(f"PDD HTTP错误 [{api_name}]: {e}")
        raise PDDError("HTTP", str(e))
    except Exception as e:
        log.error(f"PDD 请求异常 [{api_name}]: {e}")
        raise PDDError("NETWORK", str(e))

    # 错误响应
    if "error_response" in body:
        err = body["error_response"]
        raise PDDError(err.get("error_code"), err.get("error_msg", ""))

    # 正常响应：key = api_name 的 . 替换为 _ 再加 _response
    resp_key = f"{api_name.replace('.', '_')}_response"
    return body.get(resp_key, body)


# ============ OAuth 授权 ============
def build_oauth_url(state: str = "") -> str:
    """生成拼多多 OAuth 授权页面 URL"""
    params = {
        "client_id": PDD_CLIENT_ID,
        "response_type": "code",
        "redirect_uri": OAUTH_REDIRECT_URI,
        "scope": "pdd.goods pdd.order pdd.ddk",
    }
    if state:
        params["state"] = state
    return f"{PDD_OAUTH_URL}?{urlencode(params)}"


def exchange_token(code: str) -> Dict[str, Any]:
    """
    用授权码 code 换取 access_token
    返回 {"access_token": ..., "refresh_token": ..., "expires_in": ...}
    """
    return pdd_request("pdd.pop.auth.token.create", {"code": code})


def refresh_access_token(refresh_token: str) -> Dict[str, Any]:
    """刷新 access_token"""
    return pdd_request("pdd.pop.auth.token.refresh", {"refresh_token": refresh_token})


# ============ 选品 —— 多多进宝商品搜索（✅ 多多进宝推手角色也能调） ============
def search_ddk_goods(keyword: str = "", category_id: int = 0,
                     sort_type: int = 0, page: int = 1,
                     page_size: int = 20,
                     access_token: str = PDD_ACCESS_TOKEN) -> Dict[str, Any]:
    """
    pdd.ddk.goods.search — 多多进宝商品查询（选品用）
    ⚠️ 此接口【多多进宝推手】角色也有调用权限！
    """
    if MOCK_MODE:
        return _mock.mock_ddk_search(keyword, category_id, sort_type, page, page_size)
    params = {
        "keyword": keyword,
        "page": page,
        "page_size": page_size,
        "sort_type": sort_type,
    }
    if category_id:
        params["cat_id"] = category_id
    return pdd_request("pdd.ddk.goods.search", params, access_token=access_token)


def get_ddk_categories(access_token: str = PDD_ACCESS_TOKEN) -> Dict[str, Any]:
    """多多进宝商品分类"""
    if MOCK_MODE:
        return _mock.mock_ddk_categories()
    return pdd_request("pdd.ddk.goods.cats.get", {}, access_token=access_token)


# ============ 店铺商品类目 ============
def get_authorization_cats(parent_cat_id: int = 0,
                           access_token: str = PDD_ACCESS_TOKEN) -> Dict[str, Any]:
    """pdd.goods.authorization.cats — 店铺可发布的商品类目"""
    if MOCK_MODE:
        return _mock.mock_authorization_cats(parent_cat_id)
    return pdd_request("pdd.goods.authorization.cats",
                      {"parent_cat_id": parent_cat_id},
                      access_token=access_token)


def fetch_all_shop_categories(access_token: str = PDD_ACCESS_TOKEN) -> List[Dict]:
    """递归拉取店铺所有可发布类目"""
    if MOCK_MODE:
        return _mock.mock_shop_categories()
    result = []

    def _walk(parent_id: int, level: int):
        try:
            resp = get_authorization_cats(parent_cat_id=parent_id, access_token=access_token)
        except PDDError as e:
            log.warning(f"获取类目失败 parent={parent_id}: {e}")
            return
        cats = resp.get("goods_cats", []) or resp.get("authorization_cats", []) or []
        for c in cats:
            item = {
                "cat_id": c.get("cat_id"),
                "cat_name": c.get("cat_name", ""),
                "parent_cat_id": parent_id,
                "level": level,
            }
            result.append(item)
            # 递归子类目
            _walk(c.get("cat_id"), level + 1)

    _walk(0, 1)
    return result


def get_category_template(category_id: int,
                          access_token: str = PDD_ACCESS_TOKEN) -> Dict[str, Any]:
    """
    pdd.goods.cat.template.get — 类目属性模板（真实上架必填！）

    返回: [{ref_pid, pid_name, type(1单选/2多选/3输入), values:[{vid, value}], is_required}]
    pdd.goods.add 的 goods_properties 需要完整填这些 ref_pid + vid/value
    """
    return pdd_request("pdd.goods.cat.template.get",
                      {"category_id": category_id},
                      access_token=access_token)


def build_default_properties(category_id: int,
                             access_token: str = PDD_ACCESS_TOKEN) -> str:
    """
    根据类目模板自动生成一份"尽可能合规"的属性JSON
    策略：必填的选第一个value，可选的跳过；输入型属性留空让用户填

    返回 JSON 字符串，可直接塞给 goods_properties
    """
    try:
        resp = get_category_template(category_id, access_token=access_token)
    except PDDError as e:
        log.warning(f"获取类目模板失败 cat={category_id}: {e}")
        return json.dumps([{"ref_pid": 1000, "value": "自动上架"}], ensure_ascii=False)

    props = []
    templates = resp.get("goods_properties", []) or []
    for tpl in templates:
        ref_pid = tpl.get("ref_pid")
        tname = tpl.get("pid_name", "")
        ptype = tpl.get("type", 1)    # 1=单选 2=多选 3=输入
        required = tpl.get("is_required", False)
        values = tpl.get("values", []) or []

        if ptype in (1, 2) and values:
            # 有选项的，必填选第一个值，可选也选第一个（拼多多对可选属性常要求填）
            first = values[0]
            props.append({
                "ref_pid": ref_pid,
                "vid": first.get("vid"),
                "value": first.get("value", ""),
            })
        elif ptype == 3 and required:
            # 输入型必填属性——填个通用默认值
            props.append({
                "ref_pid": ref_pid,
                "value": f"自动生成-{tname}",
            })

    # 兜底：至少有一个属性
    if not props:
        props = [{"ref_pid": 1000, "value": "自动上架"}]

    return json.dumps(props, ensure_ascii=False)


# ============ 商品列表/详情 ============
def list_shop_goods(page: int = 1, page_size: int = 100,
                    status: int = 0, access_token: str = PDD_ACCESS_TOKEN) -> Dict[str, Any]:
    """
    pdd.goods.list.get — 店铺内商品列表
    status: 0=全部 1=在售 2=下架
    """
    if MOCK_MODE:
        return _mock.mock_list_shop_goods(page, page_size, access_token)
    return pdd_request("pdd.goods.list.get",
                      {"page": page, "page_size": page_size, "status": status},
                      access_token=access_token)


def get_goods_detail(goods_id: str, access_token: str = PDD_ACCESS_TOKEN) -> Dict[str, Any]:
    """pdd.goods.detail.get — 商品详情"""
    if MOCK_MODE:
        return _mock.mock_goods_detail(goods_id, access_token)
    return pdd_request("pdd.goods.detail.get", {"goods_id": goods_id},
                      access_token=access_token)


# ============ 商品创建/上架 ============
def add_goods(goods_data: Dict[str, Any],
              access_token: str = PDD_ACCESS_TOKEN) -> Dict[str, Any]:
    """pdd.goods.add — 创建并发布商品"""
    if MOCK_MODE:
        return _mock.mock_add_goods(goods_data)
    # pdd.goods.add 的 sku_list / carousel_gallery / goods_properties 都要求序列化为 JSON 字符串
    for k in ("sku_list", "carousel_gallery", "goods_properties"):
        if k in goods_data and not isinstance(goods_data[k], str):
            goods_data[k] = json.dumps(goods_data[k], ensure_ascii=False)

    return pdd_request("pdd.goods.add", goods_data, access_token=access_token)


def commit_draft(goods_data: Dict[str, Any],
                 access_token: str = PDD_ACCESS_TOKEN) -> Dict[str, Any]:
    """pdd.goods.list_commit / pdd.goods.edit.goods.commit — 提交草稿上架"""
    for k in ("sku_list", "carousel_gallery", "goods_properties"):
        if k in goods_data and not isinstance(goods_data[k], str):
            goods_data[k] = json.dumps(goods_data[k], ensure_ascii=False)
    return pdd_request("pdd.goods.edit.goods.commit", goods_data, access_token=access_token)


def set_sale_status(goods_id: str, is_on_sale: bool = True,
                    access_token: str = PDD_ACCESS_TOKEN) -> Dict[str, Any]:
    """pdd.goods.sale.status.set — 上架/下架商品"""
    if MOCK_MODE:
        return _mock.mock_set_sale_status(goods_id, is_on_sale, access_token)
    return pdd_request("pdd.goods.sale.status.set", {
        "goods_id": goods_id,
        "is_on_sale": 1 if is_on_sale else 0,
    }, access_token=access_token)


def update_sku_price(goods_id: str, sku_prices: List[Dict],
                     access_token: str = PDD_ACCESS_TOKEN) -> Dict[str, Any]:
    """修改 SKU 价格, sku_prices = [{"sku_id": ..., "price": ...}, ...]"""
    return pdd_request("pdd.goods.sku.price.update", {
        "goods_id": goods_id,
        "sku_prices": json.dumps(sku_prices),
    }, access_token=access_token)


def update_quantity(goods_id: str, sku_quantities: List[Dict],
                    access_token: str = PDD_ACCESS_TOKEN) -> Dict[str, Any]:
    """修改 SKU 库存"""
    return pdd_request("pdd.goods.quantity.update", {
        "goods_id": goods_id,
        "sku_quantities": json.dumps(sku_quantities),
    }, access_token=access_token)


# ============ 订单查询 ============
def list_orders(page: int = 1, page_size: int = 100,
                order_status: int = 0, start_date: str = "", end_date: str = "",
                access_token: str = PDD_ACCESS_TOKEN) -> Dict[str, Any]:
    """pdd.order.list.get — 订单列表"""
    if MOCK_MODE:
        return _mock.mock_list_orders(page, page_size, start_date, end_date, access_token)
    params = {"page": page, "page_size": page_size, "order_status": order_status}
    if start_date:
        params["start_confirm_at"] = int(time.mktime(
            time.strptime(start_date, "%Y-%m-%d")))
    if end_date:
        # 当天加到23:59
        params["end_confirm_at"] = int(time.mktime(
            time.strptime(end_date + " 23:59:59", "%Y-%m-%d %H:%M:%S")))
    return pdd_request("pdd.order.list.get", params, access_token=access_token)


def get_order_detail(order_sn: str, access_token: str = PDD_ACCESS_TOKEN) -> Dict[str, Any]:
    """pdd.order.detail.get — 订单详情"""
    return pdd_request("pdd.order.detail.get", {"order_sn": order_sn},
                       access_token=access_token)
