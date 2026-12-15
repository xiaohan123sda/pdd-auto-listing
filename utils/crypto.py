"""简单 AES 加密 —— 用于加密存储拼多多登录密码等敏感信息"""
import os
import base64
from Crypto.Cipher import AES
from Crypto.Util.Padding import pad, unpad

# 如果 pycryptodome 没有装，降级用 base64 + 简单 XOR（仅 Mock/开发用）
try:
    HAS_CRYPTO = True
except Exception:
    HAS_CRYPTO = False

_SECRET = os.environ.get("PWD_ENCRYPT_KEY", "pdd-auto-listing-secret-key-32bytes!")[:32].encode()


def encrypt(text: str) -> str:
    """加密字符串 → base64"""
    if not text:
        return ""
    try:
        from Crypto.Cipher import AES as _AES
        cipher = _AES.new(_SECRET, AES.MODE_ECB)
        padded = pad(text.encode(), AES.block_size)
        return "AES:" + base64.b64encode(cipher.encrypt(padded)).decode()
    except Exception:
        # 降级：base64 + 简单 XOR
        xored = bytes(b ^ _SECRET[i % len(_SECRET)] for i, b in enumerate(text.encode()))
        return "XOR:" + base64.b64encode(xored).decode()


def decrypt(token: str) -> str:
    """解密 base64 → 原字符串"""
    if not token:
        return ""
    try:
        from Crypto.Cipher import AES as _AES
        if token.startswith("AES:"):
            raw = base64.b64decode(token[4:])
            cipher = _AES.new(_SECRET, AES.MODE_ECB)
            return unpad(cipher.decrypt(raw), AES.block_size).decode()
        if token.startswith("XOR:"):
            raw = base64.b64decode(token[4:])
            return bytes(b ^ _SECRET[i % len(_SECRET)] for i, b in enumerate(raw)).decode()
    except Exception:
        pass
    return ""
