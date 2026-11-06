"""管理入口的登录与会话。

只锁管理面：问答与目录对内网匿名开放，管理页与写接口要登录。
没配口令时一律关闭——配置缺失是「关」，不是「开」。

两条鉴权路径：
- 登录页换来的会话 Cookie，人用浏览器走这条；
- HTTP Basic，脚本用 curl 走这条（保留是为了不破坏已有调用）。
"""

import base64
import hashlib
import hmac
import secrets
from dataclasses import dataclass
from typing import Callable

from fastapi import HTTPException, Request

ADMIN_REQUEST_HEADER = "x-admin-request"
SESSION_COOKIE = "kb_admin"
SESSION_MAX_AGE = 7 * 24 * 3600
_WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_REALM = 'Basic realm="parking-kb-admin", charset="UTF-8"'
# 换掉这个常量等于一次全局登出。
_SESSION_KEY = b"parking-kb-admin-session-v1"


@dataclass(frozen=True)
class AdminAuth:
    username: str
    password: str

    @property
    def enabled(self) -> bool:
        return bool(self.password)

    def verify(self, username: str, password: str) -> bool:
        # 先编码：compare_digest 对含非 ASCII 的 str 会抛 TypeError，中文口令不能崩。
        return secrets.compare_digest(
            username.encode("utf-8"), self.username.encode("utf-8")
        ) and secrets.compare_digest(
            password.encode("utf-8"), self.password.encode("utf-8")
        )

    def session_token(self) -> str:
        """口令既当密钥，所以改口令 = 所有已签发的会话立即失效。"""
        return hmac.new(
            self.password.encode("utf-8"), _SESSION_KEY, hashlib.sha256
        ).hexdigest()

    def verify_session(self, token: str) -> bool:
        return bool(token) and secrets.compare_digest(token, self.session_token())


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


def is_authenticated(request: Request, auth: AdminAuth | None) -> bool:
    """`auth=None` 表示不启用鉴权，只给测试与本地开发用。"""
    if auth is None:
        return True
    if not auth.enabled:
        return False
    if auth.verify_session(request.cookies.get(SESSION_COOKIE, "")):
        return True
    credentials = _parse_basic(request.headers.get("authorization", ""))
    return credentials is not None and auth.verify(*credentials)


def admin_dependency(auth: AdminAuth | None) -> Callable[[Request], None]:
    """接口层守卫。页面跳转不归它管，那条路在路由里自己做重定向。"""

    def dependency(request: Request) -> None:
        if auth is None:
            return
        if not auth.enabled:
            raise HTTPException(status_code=503, detail="未配置管理口令，管理功能已关闭")
        if not is_authenticated(request, auth):
            raise HTTPException(
                status_code=401, detail="需要管理口令", headers={"WWW-Authenticate": _REALM}
            )
        # 自定义头跨源发不出来，用它挡 CSRF；Cookie 侧还有 SameSite=Lax 兜一层。
        if (
            request.method in _WRITE_METHODS
            and request.headers.get(ADMIN_REQUEST_HEADER) != "1"
        ):
            raise HTTPException(status_code=403, detail="缺少管理请求头")

    return dependency
