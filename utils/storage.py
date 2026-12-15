"""
对象存储统一抽象 —— 支持 Cloudflare R2 / AWS S3 / 阿里云 OSS / 本地磁盘

设计原则：
  - 所有图片以 URL 形式存储在 DB，不存二进制
  - 选品时抓到的拼多多图片：直接用拼多多 CDN URL（免费，不下载）
  - 上架/发货/自定义图片：可选转存到自己的对象存储（避免拼多多封禁图片）
  - 本地开发无对象存储时：自动 fallback 到本地 static/images/

免费对象存储推荐：
  1. Cloudflare R2 —— 免费 10GB + 100万次请求/月，国内访问快，S3 兼容
     https://dash.cloudflare.com → R2 → Create bucket
  2. Backblaze B2 —— 免费 10GB，S3 兼容
  3. Supabase Storage —— 免费 1GB

环境变量（生产必须设置）：
  STORAGE_PROVIDER = r2 | s3 | oss | local
  STORAGE_BUCKET   = your-bucket-name
  STORAGE_ENDPOINT = https://xxx.r2.cloudflarestorage.com
  STORAGE_KEY      = AKIAxxxx
  STORAGE_SECRET   = xxxxxxxx
  STORAGE_PUBLIC_URL = https://cdn.yourdomain.com  # 可选，自定义 CDN 域名

同时兼容 Neon AWS_* 环境变量：
  AWS_ENDPOINT_URL_S3, AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY
"""
import os, hashlib, mimetypes, urllib.request, urllib.error
from pathlib import Path
from datetime import datetime

BASE_DIR = Path(__file__).parent.parent.resolve()
LOCAL_IMG_DIR = BASE_DIR / "static" / "images"
LOCAL_IMG_DIR.mkdir(parents=True, exist_ok=True)


# ============ 配置 —— 动态读取（解决 import 时机问题）============
def _cfg() -> dict:
    """每次调用都从 os.environ 最新读取 —— 确保 load_dotenv() 之后才读"""
    # 优先 STORAGE_*，fallback 到 Neon 风格的 AWS_*
    return {
        "provider": os.getenv("STORAGE_PROVIDER", "local").lower(),
        "bucket": os.getenv("STORAGE_BUCKET", os.getenv("AWS_BUCKET", "")),
        "endpoint": os.getenv("STORAGE_ENDPOINT", os.getenv("AWS_ENDPOINT_URL_S3", "")),
        "key": os.getenv("STORAGE_KEY", os.getenv("AWS_ACCESS_KEY_ID", "")),
        "secret": os.getenv("STORAGE_SECRET", os.getenv("AWS_SECRET_ACCESS_KEY", "")),
        "public_url": os.getenv("STORAGE_PUBLIC_URL", ""),
        "region": os.getenv("AWS_REGION", "ap-southeast-1"),
    }


def _has_remote() -> bool:
    c = _cfg()
    return bool(c["provider"] in ("r2", "s3", "oss") and c["bucket"] and c["key"])


# ============ 工具函数 ============
def _gen_key(url_or_name: str, content_type: str = "image/jpeg") -> str:
    """生成对象存储的 key（路径），按日期+哈希组织"""
    date_path = datetime.now().strftime("%Y/%m/%d")
    h = hashlib.md5(url_or_name.encode()).hexdigest()[:12]
    ext = mimetypes.guess_extension(content_type) or ".jpg"
    return f"goods/{date_path}/{h}{ext}"


def _download_bytes(url: str, timeout: int = 15) -> tuple[bytes, str]:
    """从远程 URL 下载图片，返回 (二进制, content_type)"""
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Referer": "https://mobile.yangkeduo.com/",
    })
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = resp.read()
        ct = resp.headers.get("Content-Type", "image/jpeg")
    return data, ct


def get_public_url(key: str) -> str:
    """根据 storage key 生成公开访问的 URL"""
    c = _cfg()
    if c["public_url"]:
        return f"{c['public_url'].rstrip('/')}/{key}"
    if _has_remote() and c["provider"] == "r2":
        # R2 默认用 .r2.dev 域名
        return f"https://{c['bucket']}.{c['endpoint'].split('//')[-1].replace('.cloudflarestorage.com', '.r2.dev')}/{key}"
    if _has_remote():
        return f"{c['endpoint'].rstrip('/')}/{c['bucket']}/{key}"
    # 本地 fallback
    return f"/static/images/{Path(key).name}"


# ============ 上传 ============
def _upload_to_storage(key: str, data: bytes, ct: str) -> str:
    """
    远程上传内部函数 —— 返回 provider 名称或 "local"（fallback）
    
    成功上传到远程返回 provider 名，失败返回 "local"
    """
    c = _cfg()
    if not _has_remote():
        return "local"
    
    try:
        from botocore.config import Config as BotoConfig
        # Neon Storage 强制 path-style addressing
        cfg = BotoConfig(s3={"addressing_style": "path"})
        
        if c["provider"] in ("r2", "s3"):
            import boto3
            session = boto3.Session(aws_access_key_id=c["key"], aws_secret_access_key=c["secret"])
            s3 = session.client(
                "s3",
                endpoint_url=c["endpoint"],
                region_name=c["region"],
                config=cfg,
            )
            s3.put_object(
                Bucket=c["bucket"], Key=key, Body=data,
                ContentType=ct,
            )
            return c["provider"]
        elif c["provider"] == "oss":
            import oss2
            auth = oss2.Auth(c["key"], c["secret"])
            bucket = oss2.Bucket(auth, c["endpoint"], c["bucket"])
            bucket.put_object(key, data, headers={"Content-Type": ct})
            return "oss"
    except ImportError:
        pass  # 没装 SDK → fallback 本地
    except Exception as e:
        print(f"⚠️ 对象存储上传失败，fallback 本地：{e}")
    return "local"


def upload_from_url(source_url: str, key: str = None) -> dict:
    """
    从远程 URL 下载图片 → 上传到对象存储（或本地 fallback）
    
    返回：
      {
        "key": "goods/2026/12/15/abc123.jpg",
        "url": "https://cdn.xxx.com/goods/2026/12/15/abc123.jpg",
        "size": 12345,
        "content_type": "image/jpeg",
        "provider": "r2" | "local"
      }
    """
    c = _cfg()
    has_remote = _has_remote()
    
    # 如果 source_url 已经是拼多多/其他 CDN 的 URL，直接返回不转存（省流量）
    SKIP_HOSTS = ["pinduoduo.com", "yangkeduo.com", "huaban.com", "alicdn.com", "taobaocdn.com"]
    if any(h in source_url for h in SKIP_HOSTS) and not has_remote:
        return {
            "key": "",
            "url": source_url,  # 直接用原始 CDN URL
            "size": 0,
            "content_type": "image/jpeg",
            "provider": "passthrough",
            "skipped": True,
        }
    
    # 下载
    try:
        data, ct = _download_bytes(source_url)
    except Exception as e:
        return {"key": "", "url": source_url, "error": str(e), "provider": "passthrough"}
    
    # 生成 key
    if not key:
        key = _gen_key(source_url, ct)
    
    size = len(data)
    
    # 远程上传
    provider = _upload_to_storage(key, data, ct)
    
    # 本地 fallback
    if provider == "local":
        local_path = LOCAL_IMG_DIR / Path(key).name
        local_path.write_bytes(data)
    
    return {
        "key": key,
        "url": get_public_url(key) if provider != "local" else f"/static/images/{Path(key).name}",
        "size": size,
        "content_type": ct,
        "provider": provider,
    }


def upload_from_bytes(data: bytes, filename: str, content_type: str = "image/jpeg") -> dict:
    """直接上传二进制（用于后续自己生成的图片）"""
    key = _gen_key(filename, content_type)
    provider = _upload_to_storage(key, data, content_type)
    
    if provider == "local":
        (LOCAL_IMG_DIR / Path(key).name).write_bytes(data)
    
    return {
        "key": key,
        "url": get_public_url(key) if provider != "local" else f"/static/images/{Path(key).name}",
        "size": len(data),
        "content_type": content_type,
        "provider": provider,
    }


def delete(key: str) -> bool:
    """删除对象（本地或远程）"""
    if not key:
        return True
    c = _cfg()
    if _has_remote():
        try:
            from botocore.config import Config as BotoConfig
            cfg = BotoConfig(s3={"addressing_style": "path"})
            if c["provider"] in ("r2", "s3"):
                import boto3
                session = boto3.Session(aws_access_key_id=c["key"], aws_secret_access_key=c["secret"])
                s3 = session.client("s3", endpoint_url=c["endpoint"], region_name=c["region"], config=cfg)
                s3.delete_object(Bucket=c["bucket"], Key=key)
            return True
        except Exception:
            return False
    # 本地
    p = LOCAL_IMG_DIR / Path(key).name
    if p.exists():
        p.unlink()
    return True


# ============ 批量转存（一次性把现有商品图片搬到对象存储） ============
def batch_migrate(products: list) -> dict:
    """
    批量转存商品图片到对象存储
    
    用法（在 Flask shell 或脚本里）：
        from db.database import SessionLocal
        from db.models import Product
        from utils.storage import batch_migrate
        
        db = SessionLocal()
        products = db.query(Product).filter(Product.goods_image.like('%huaban%')).all()
        result = batch_migrate(products)
        db.commit()
        db.close()
        print(result)
    """
    stats = {"total": len(products), "migrated": 0, "skipped": 0, "failed": 0}
    for p in products:
        if not p.goods_image:
            stats["skipped"] += 1
            continue
        result = upload_from_url(p.goods_image)
        if result.get("skipped") or result.get("error"):
            stats["skipped"] += 1
            continue
        # 更新 Product
        p.goods_image = result["url"]
        stats["migrated"] += 1
    
    return stats


# ============ 状态 ============
def status() -> dict:
    """返回当前存储配置状态（给前端 Dashboard 用）"""
    c = _cfg()
    return {
        "provider": c["provider"],
        "bucket": c["bucket"],
        "configured": _has_remote(),
        "local_img_count": len(list(LOCAL_IMG_DIR.glob("*"))),
        "local_img_size_mb": round(sum(f.stat().st_size for f in LOCAL_IMG_DIR.glob("*")) / 1024 / 1024, 2),
    }
