"""管理入口的共享口令。

只锁管理面：问答与目录对内网匿名开放，管理页与三个管理接口要口令。
没配口令时一律关闭——配置缺失是「关」，不是「开」。
"""

import base64
import secrets
from dataclasses import dataclass
from typing import Callable

from fastapi import HTTPException, Request

ADMIN_REQUEST_HEADER = "x-admin-request"
_WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_REALM = 'Basic realm="parking-kb-admin", charset="UTF-8"'


@dataclass(frozen=True)
class AdminAuth:
    username: str
    password: str

    @property
    def enabled(self) -> bool:
        return bool(self.password)


def _parse_basic(header: str) -> tuple[str, str] | None:
    scheme, _, payload = header.partition(" ")
    if scheme.lower() != "basic" or not payload:
        return None
    try:
        decoded = base64.b64decode(payload, validate=True).decode("utf-8")
    except (ValueError, UnicodeDecodeError):
        return None
    user, separator, password = decoded.partition(":")
    return (user, password) if separator else None


def admin_dependency(auth: AdminAuth | None) -> Callable[[Request], None]:
    """`auth=None` 表示不启用鉴权，只给测试与本地开发用。"""

    def dependency(request: Request) -> None:
        if auth is None:
            return
        if not auth.enabled:
            raise HTTPException(status_code=503, detail="未配置管理口令，管理功能已关闭")
        credentials = _parse_basic(request.headers.get("authorization", ""))
        if credentials is None or not (
            secrets.compare_digest(credentials[0], auth.username)
            and secrets.compare_digest(credentials[1], auth.password)
        ):
            raise HTTPException(
                status_code=401, detail="需要管理口令", headers={"WWW-Authenticate": _REALM}
            )
        # 浏览器会替用户带着 Basic 凭据发跨站请求；自定义头跨源发不出来，用它挡 CSRF。
        if (
            request.method in _WRITE_METHODS
            and request.headers.get(ADMIN_REQUEST_HEADER) != "1"
        ):
            raise HTTPException(status_code=403, detail="缺少管理请求头")

    return dependency
