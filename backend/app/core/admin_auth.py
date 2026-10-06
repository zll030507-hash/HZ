"""管理后台鉴权：管理密钥放在环境变量 ADMIN_KEY 中（不写进任何文件），请求头 X-Admin-Key 与之相同才能操作。

- 没有设置 ADMIN_KEY：管理功能整体关闭，所有管理接口返回 503
- 密钥错误或缺失：401
- 比较用 hmac.compare_digest，避免按耗时猜出密钥
演示链接公开访问，密钥要足够长（生成方法见 docs/admin-api.md）。
"""
import hmac
import os

from fastapi import Header, HTTPException

MIN_KEY_LENGTH = 16


def require_admin(x_admin_key: str | None = Header(default=None)) -> None:
    expected = os.getenv("ADMIN_KEY", "")
    if len(expected) < MIN_KEY_LENGTH:
        raise HTTPException(status_code=503, detail="管理功能未开启：请设置环境变量 ADMIN_KEY（至少 16 位）")
    if not x_admin_key or not hmac.compare_digest(x_admin_key.encode("utf-8"), expected.encode("utf-8")):
        raise HTTPException(status_code=401, detail="管理密钥错误")
