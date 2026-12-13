"""登录认证：本地账号 + HMAC 签名 token。

- 账号存 ``data/users.json``（用户名 → {salt, hash, role}，PBKDF2-SHA256），
  文件不存在时自动播种默认账号（见 ``DEFAULT_USERS``）
- 签名密钥存 ``data/auth_secret.key``（首次随机生成，跨重启保持 token 有效）
- token 为 ``base64url(payload).base64url(hmac)``，payload 含 user/role/exp；
  无状态校验，不落库

默认账号（家庭本地工具，首次启动播种，可删 users.json 重置后改密码）：
- malin / 123456（学生：只能背单词 + 提交成绩）
- teacher / 123456（教师：全部功能）
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from pathlib import Path

from . import dbreg

DEFAULT_USERS = {
    "malin": ("123456", "student"),
    "mxy": ("mxy123", "student"),
    "teacher": ("123456", "teacher"),
}
TOKEN_TTL = 30 * 24 * 3600  # 30 天
LOGIN_WINDOW_SEC = 300.0
DEFAULT_LOGIN_MAX_FAILS = 10


def _default_dir() -> Path:
    """统一跟随 dbreg.data_dir()（支持 $GRAMMAR_KB_DATA_DIR 整目录隔离）。"""
    return Path(dbreg.data_dir())


def _pbkdf2(password: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 60_000).hex()


class UserStore:
    """users.json 的读写与校验。"""

    def __init__(self, path: Path | None = None):
        path_env = os.environ.get("GRAMMAR_KB_USERS")
        self.path = Path(path_env) if path_env else (path or _default_dir() / "users.json")
        self._users: dict | None = None

    def _load(self) -> dict:
        if self._users is not None:
            return self._users
        if self.path.exists():
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
            except Exception as exc:
                # 严禁在已有 users.json 读取/解析失败时静默覆盖重置为默认弱密码！
                raise RuntimeError(f"账号文件损坏或无法解析，拒绝重置默认密码: {self.path}") from exc
            if not isinstance(data, dict):
                raise RuntimeError(f"账号文件格式非法（需为 JSON 对象）: {self.path}")
            self._users = data
            return self._users
        users = {}
        for name, (pwd, role) in DEFAULT_USERS.items():
            salt = secrets.token_hex(8)
            users[name] = {"salt": salt, "hash": _pbkdf2(pwd, salt), "role": role}
        self._users = users
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(users, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass  # 只读环境也能跑（每次进程内重建）
        return users

    def list_users(self) -> list[dict]:
        return [{"user": k, "role": v.get("role", "student")}
                for k, v in self._load().items()]

    def add_user(self, user: str, password: str, role: str = "student") -> None:
        import re as _re
        user = (user or "").strip()
        if not _re.fullmatch(r"[A-Za-z0-9_-]{2,32}", user):
            raise ValueError("用户名须为 2-32 位字母/数字/_/-")
        if len(password or "") < 4:
            raise ValueError("密码至少 4 位")
        users = self._load()
        if user in users:
            raise ValueError("用户已存在")
        salt = secrets.token_hex(8)
        users[user] = {"salt": salt, "hash": _pbkdf2(password, salt),
                       "role": role if role in ("student", "teacher") else "student"}
        self._save(users)

    def delete_user(self, user: str) -> None:
        users = self._load()
        if user not in users:
            raise ValueError("用户不存在")
        if users[user].get("role") == "teacher":
            raise ValueError("教师账号不可删除")
        del users[user]
        self._save(users)

    def _save(self, users: dict) -> None:
        self._users = users
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(users, ensure_ascii=False, indent=2),
                             encoding="utf-8")

    def verify(self, user: str, password: str) -> str | None:
        """校验成功返回角色，失败返回 None。"""
        rec = self._load().get(user)
        if not rec:
            return None
        if hmac.compare_digest(_pbkdf2(password, rec["salt"]), rec["hash"]):
            return rec["role"]
        return None


def _secret_path() -> Path:
    env = os.environ.get("GRAMMAR_KB_AUTH_SECRET")
    return Path(env) if env else _default_dir() / "auth_secret.key"


# 签名秘钥进程内缓存（路径 → 内容）：签发/校验每个请求都要读秘钥，
# 原来 exists()+read_bytes() 每请求两次文件系统调用；秘钥启动后不变，
# 首次读入内存即可。按路径做键——测试把 GRAMMAR_KB_AUTH_SECRET 指到
# 各自 tmp 路径时各取各的，互不串味；直接重写秘钥文件后调
# _reset_secret_cache() 失效缓存。
_secret_cache: dict[str, bytes] = {}


def _load_secret() -> bytes:
    p = _secret_path()
    key = str(p)
    cached = _secret_cache.get(key)
    if cached is not None:
        return cached
    if p.exists():
        s = p.read_bytes()
    else:
        s = secrets.token_bytes(32)
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(s)
        except Exception:
            pass
    _secret_cache[key] = s
    return s


def _reset_secret_cache() -> None:
    """测试/换钥钩子：清空秘钥缓存，下次 _load_secret 重新读盘/生成。"""
    _secret_cache.clear()


class LoginRateLimiter:
    """基于内存滑动窗口的登录失败防爆破限流器（按 IP+用户名 计数）。"""

    def __init__(self, window_sec: float = LOGIN_WINDOW_SEC, max_fails: int = DEFAULT_LOGIN_MAX_FAILS):
        self.window_sec = window_sec
        self.max_fails = max_fails
        self._fails: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def _limit(self) -> int:
        raw = os.environ.get("GRAMMAR_KB_LOGIN_MAX_FAILS")
        if raw is not None:
            try:
                return max(1, int(raw))
            except ValueError:
                pass
        return self.max_fails

    def check_allowed(self, key: str) -> bool:
        now = time.monotonic()
        cutoff = now - self.window_sec
        limit = self._limit()
        with self._lock:
            ts_list = [t for t in self._fails.get(key, []) if t > cutoff]
            if ts_list:
                self._fails[key] = ts_list
            else:
                self._fails.pop(key, None)
            return len(ts_list) < limit

    def record_failure(self, key: str) -> None:
        now = time.monotonic()
        cutoff = now - self.window_sec
        with self._lock:
            if len(self._fails) > 2048:
                for k in list(self._fails):
                    kept = [t for t in self._fails[k] if t > cutoff]
                    if kept:
                        self._fails[k] = kept
                    else:
                        self._fails.pop(k, None)
            ts_list = [t for t in self._fails.get(key, []) if t > cutoff]
            ts_list.append(now)
            self._fails[key] = ts_list

    def clear(self, key: str) -> None:
        with self._lock:
            self._fails.pop(key, None)

    def reset_all(self) -> None:
        with self._lock:
            self._fails.clear()


login_limiter = LoginRateLimiter()


def reset_login_limiter() -> None:
    login_limiter.reset_all()


def make_token(user: str, role: str, ttl: int = TOKEN_TTL) -> str:
    payload = json.dumps(
        {"user": user, "role": role, "exp": int(time.time()) + ttl}, separators=(",", ":")
    ).encode()
    body = base64.urlsafe_b64encode(payload)
    sig = hmac.new(_load_secret(), body, hashlib.sha256).digest()
    return f"{body.decode()}.{base64.urlsafe_b64encode(sig).decode()}"


def read_token(token: str) -> dict | None:
    """校验签名与过期时间；有效返回 payload，无效返回 None。"""
    try:
        body_b64, sig_b64 = token.split(".", 1)
        body = body_b64.encode()
        expect = hmac.new(_load_secret(), body, hashlib.sha256).digest()
        if not hmac.compare_digest(base64.urlsafe_b64decode(sig_b64), expect):
            return None
        payload = json.loads(base64.urlsafe_b64decode(body))
        if payload.get("exp", 0) < time.time():
            return None
        return payload
    except Exception:
        return None
