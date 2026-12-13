"""登录认证与角色权限测试。

- UserStore：默认播种、校验、坏密码
- token：签发/读取、过期、篡改
- HTTP 权限矩阵：未登录 401；学生放行 vocabulary/成绩读写等学习端点；教师全通
"""
import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402

from grammar_kb.auth import UserStore, make_token, read_token  # noqa: E402
from grammar_kb.server import create_app  # noqa: E402


@pytest.fixture()
def users_file(tmp_path, monkeypatch):
    p = tmp_path / "users.json"
    monkeypatch.setenv("GRAMMAR_KB_USERS", str(p))
    monkeypatch.setenv("GRAMMAR_KB_AUTH_SECRET", str(tmp_path / "secret.key"))
    return p


@pytest.fixture()
def client(users_file, tmp_path, monkeypatch):
    # 隔离成绩库到 tmp：默认路径探测会命中真实 iCloud exam.db，既有数据会干扰断言
    monkeypatch.setenv("GRAMMAR_KB_EXAM_DB", str(tmp_path / "exam.db"))
    app = create_app()
    with TestClient(app) as c:
        yield c


def _login(c, user, password):
    r = c.post("/auth/login", json={"user": user, "password": password})
    assert r.status_code == 200, r.text
    return r.json()["data"]


# ---- UserStore / token ------------------------------------------------------ #

def test_user_store_seeds_defaults(users_file):
    s = UserStore()
    assert s.verify("malin", "123456") == "student"
    assert s.verify("teacher", "123456") == "teacher"
    assert s.verify("malin", "wrong") is None
    assert s.verify("nobody", "123456") is None
    # 播种后确实落盘
    assert users_file.exists()


def test_token_roundtrip(users_file):
    t = make_token("malin", "malin", ttl=60)
    assert read_token(t) is not None
    # 过期
    t2 = make_token("malin", "malin", ttl=-1)
    assert read_token(t2) is None
    # 篡改
    assert read_token(t[:-4] + "AAAA") is None
    assert read_token("not-a-token") is None


# ---- HTTP 权限矩阵 ---------------------------------------------------------- #

def test_login_wrong_password(client):
    r = client.post("/auth/login", json={"user": "malin", "password": "nope"})
    assert r.status_code == 401


def test_no_token_401(client):
    assert client.get("/stats").status_code == 401
    assert client.get("/exams").status_code == 401
    # 白名单放行
    assert client.get("/").status_code == 200


def test_student_scope(client):
    tok = _login(client, "malin", "123456")["token"]
    h = {"Authorization": f"Bearer {tok}"}
    # 学生可用：背单词数据 + 查询/提交成绩
    assert client.get("/vocabulary", headers=h).status_code == 200
    r = client.post(
        "/exams", headers=h, json={"lecture": 1, "date": "2026-08-29", "score": 90}
    )
    assert r.status_code == 200
    exam_id = r.json()["data"]["id"]
    # GET /exams 已放行（成绩簿是家庭单账户库，学生看到的就是自己的成绩）：
    # 隔离库为空起步，列表里应恰有刚提交的这一条
    r_list = client.get("/exams", headers=h)
    assert r_list.status_code == 200
    rows = r_list.json()["data"]
    assert [(x["id"], x["score"]) for x in rows] == [(exam_id, 90)], rows
    # 学生禁用：改动/删除成绩（管理）、课程讲次、备课中心全量知识点
    assert client.delete("/exams/1", headers=h).status_code == 403
    assert client.put(
        "/exams/1", headers=h, json={"lecture": 1, "date": "2026-08-29", "score": 1}
    ).status_code == 403
    assert client.get("/lectures", headers=h).status_code == 403
    assert client.get("/points", headers=h).status_code == 403
    # 学生提交的成绩自己不能删（教师才能删）
    assert client.delete(f"/exams/{exam_id}", headers=h).status_code == 403


def test_teacher_full_access(client):
    tok = _login(client, "teacher", "123456")["token"]
    h = {"Authorization": f"Bearer {tok}"}
    assert client.get("/stats", headers=h).status_code == 200
    r = client.post(
        "/exams", headers=h, json={"lecture": 2, "date": "2026-08-29", "score": 88}
    )
    assert r.status_code == 200
    exam_id = r.json()["data"]["id"]
    assert client.get("/exams", headers=h).status_code == 200
    assert client.delete(f"/exams/{exam_id}", headers=h).status_code == 200


def test_bad_token_401(client):
    h = {"Authorization": "Bearer garbage.token"}
    assert client.get("/stats", headers=h).status_code == 401


def test_mxy_default_user_seeded(tmp_path, monkeypatch):
    """mxy/mxy123 学生账号随默认播种（2026-09-13 预置）。"""
    monkeypatch.setenv("GRAMMAR_KB_USERS", str(tmp_path / "users.json"))
    from grammar_kb.auth import UserStore
    s = UserStore()
    assert s.verify("mxy", "mxy123") == "student"
    assert s.verify("mxy", "wrong") is None


def test_auth_respects_data_dir_and_refuses_corrupt_overwrite(tmp_path, monkeypatch):
    """未设 GRAMMAR_KB_USERS 时跟随 GRAMMAR_KB_DATA_DIR；已有文件损坏时绝不覆盖重置默认弱口令。"""
    monkeypatch.delenv("GRAMMAR_KB_USERS", raising=False)
    monkeypatch.delenv("GRAMMAR_KB_AUTH_SECRET", raising=False)
    monkeypatch.setenv("GRAMMAR_KB_DATA_DIR", str(tmp_path))

    s = UserStore()
    assert s.verify("teacher", "123456") == "teacher"
    assert (tmp_path / "users.json").exists()

    # 模拟 users.json 损坏：必须抛 RuntimeError 且保留原损坏文件内容不被覆盖
    bad_content = "{corrupt-json"
    (tmp_path / "users.json").write_text(bad_content, encoding="utf-8")
    s2 = UserStore()
    with pytest.raises(RuntimeError, match="拒绝重置默认密码"):
        s2.verify("teacher", "123456")
    assert (tmp_path / "users.json").read_text(encoding="utf-8") == bad_content


def test_login_rate_limiter_blocks_brute_force(client, monkeypatch):
    """连续输错密码达到阈值后返回 429，成功登录或重置后恢复。"""
    from grammar_kb.auth import reset_login_limiter
    reset_login_limiter()
    monkeypatch.setenv("GRAMMAR_KB_LOGIN_MAX_FAILS", "3")
    try:
        for _ in range(3):
            r = client.post("/auth/login", json={"user": "malin", "password": "wrong"})
            assert r.status_code == 401
        r_blocked = client.post("/auth/login", json={"user": "malin", "password": "123456"})
        assert r_blocked.status_code == 429
        # 其他账号不受连带封禁
        assert client.post("/auth/login", json={"user": "teacher", "password": "123456"}).status_code == 200
    finally:
        reset_login_limiter()
