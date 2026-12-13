"""FastAPI 应用组装。

路由按领域拆在 ``routes_*.py``。``create_app`` / ``app`` / ``run_app`` / ``main``
的导入路径与拆分前的 ``grammar_kb.server`` 模块一致。
"""
from __future__ import annotations

import os
from pathlib import Path as _P
from typing import Optional

import fastapi  # noqa: F401  postponed annotations 下解析 fastapi.Request

from .. import __version__, dbreg
from ..birthday import greeting_for
from ..ingest import open_db
from ..paths import ROOT
from ..query import Query
from .ctx import AppCtx
from .http import _ok
from .routes_analytics import register_analytics
from .routes_atlas import register_atlas
from .routes_fce_micro import register_fce_micro_listen
from .routes_fce_uoe import register_fce_uoe_drill
from .routes_think import register_fce_think
from .routes_league import register_league
from .routes_sop import register_sop
from .routes_library import register_library
from .routes_micro import register_micro
from .routes_nce2 import register_nce2
from .routes_nonfiction import register_nonfiction
from .routes_plan import register_plan
from .routes_practice import register_practice
from .routes_query import register_query
from .routes_study import register_study
from .routes_video import register_video
from .routes_vocab import register_vocab
from .schemas import LoginIn

_GIT_SHA: Optional[str] = None


def _git_short() -> str:
    """当前检出的短 SHA。无 git（打包镜像、浅拷贝）时返回空串，结果进程内缓存。"""
    global _GIT_SHA
    if _GIT_SHA is not None:
        return _GIT_SHA
    import subprocess

    sha = ""
    try:
        out = subprocess.check_output(
            ["git", "-C", str(ROOT), "rev-parse", "--short", "HEAD"],
            stderr=subprocess.DEVNULL,
            timeout=2,
        )
        sha = out.decode().strip()
    except (OSError, subprocess.SubprocessError):
        sha = ""
    _GIT_SHA = sha
    return sha


def create_app(db_path: Optional[str] = None, exam_db_path: Optional[str] = None,
              fce_db_path: Optional[str] = None):
    """构造 FastAPI 应用。``db_path`` 为 None 时走默认库（GRAMMAR_KB_DB 或 data/grammar.db）；
    ``exam_db_path`` 为成绩库路径（默认 data/exam.db）。"""
    from fastapi import FastAPI, HTTPException
    from fastapi.middleware.cors import CORSMiddleware
    from fastapi.responses import JSONResponse, ORJSONResponse

    from ..exam_store import ExamStore, default_exam_db_path
    from ..auth import UserStore, login_limiter, make_token, read_token
    from ..fce_query import FcePaperStore, FceSubmissionStore
    from ..library import LibraryStore
    from ..reading import ReadingStore
    from ..recite import ReciteStore
    from ..focus import FocusStore
    from ..topics import TopicStore
    from ..video_study import VideoStore
    from ..nce2_study import Nce2Store
    from ..plan import PlanStore
    from ..vocab_exam import VocabExamStore
    from ..vocab_paper import VocabPaperStore
    from ..micro import MicroStore
    from ..league import LeagueStore
    from ..nonfiction import NonFictionStore
    from ..fce_micro_listen import FceMicroListenStore
    from ..fce_uoe_drill import UoeDrillStore
    from ..fce_think import FceThinkStore
    from ..sop import SopStore

    # exam 库路径在此先落定：显式传 None 时解析为环境变量/默认路径，
    # 避免下游 store 拿到 None 落错文件。fce 系 store 均内部解析默认（无此风险）。
    if exam_db_path is None:
        exam_db_path = default_exam_db_path()
    kbq = Query(open_db(db_path))
    exams = ExamStore(exam_db_path)
    users = UserStore()
    fce_papers = FcePaperStore(fce_db_path)
    fce_submissions = FceSubmissionStore(fce_db_path)
    reading = ReadingStore(fce_db_path)
    recite = ReciteStore(fce_db_path)
    focus = FocusStore(fce_db_path)
    topics = TopicStore(fce_db_path)
    # 视频学习（看视频 + 复述录音批改）：fce.db 同库
    video_study = VideoStore(fce_db_path)
    # NCE2 听力跟读（listen 打点 + shadow 跟读录音批改）：fce.db 同库，
    # 课文清单/mp3 为静态文件（路径解析在 nce2_study 顶部）
    nce2_study = Nce2Store(fce_db_path)
    # 计划表（教师周计划）：fce.db 同库存 tasks/notes，完成度实时聚合多库
    plan = PlanStore(fce_db_path, exam_db_path=exam_db_path,
                   grammar_db_path=db_path)
    # 作业卷管理（grammar.db：题库 answer 列 + 历次逐题对错）
    from ..homework_admin import HomeworkAdmin
    from .. import readingmore as _readingmore
    homework_admin = HomeworkAdmin()
    # 词汇级别考试：成绩登记（fce.db）。单词级别可由教师直接设定；
    # 未设定时 L0 恒开，L{n} 考试 ≥80 解锁 L{n+1}
    vocab_exam = VocabExamStore(fce_db_path)
    # 单词试卷资产（生成/存档/历史/批改列表）：fce.db 同库
    vocab_paper = VocabPaperStore(fce_db_path)
    # 微练习（每日 3 题）：题库/当日抽题/作答流水在 fce.db；题源读
    # grammar.db 作业卷、已学范围读 exam.db——路径口径与 PlanStore 相同
    micro = MicroStore(fce_db_path, exam_db_path=exam_db_path,
                       grammar_db_path=db_path)
    # 周排行榜 + 周排位赛（fce.db 独立 league_* 表，不污染真实业务表）
    league = LeagueStore(fce_db_path, grammar_db_path=db_path,
                         exam_db_path=exam_db_path)
    # Non-Fiction FCE 精读短文（静态题库 + fce.db nonfiction_attempts）
    nonfiction = NonFictionStore(fce_db_path)
    # FCE 听力微精听（40~90 秒短音频切片 + 拆坑原文 + 复听打卡）
    fce_micro_listen = FceMicroListenStore(fce_db_path)
    # FCE 语用微操（固定搭配与短语动词 + 词形变形高频微训练）
    uoe_drill = UoeDrillStore(fce_db_path)
    # FCE 口写 · 思维表达（5 级爬坡 + 一题两练 + 按孩子定向开放 + 人工批改）
    fce_think = FceThinkStore(fce_db_path)
    # 做题 SOP 错题断点贴标 + 教师端 5 大原子能力审计
    sop = SopStore(fce_db_path)
    # 泛读馆（整本书英文泛读）：路径解析沿 fce_query 模式
    # （GRAMMAR_KB_LIBRARY_DB/GRAMMAR_KB_LIBRARY_DIR → data/）
    library = LibraryStore()
    # library.db 启用 WAL：其连接不经 dbreg.connect（LibraryStore 自持短
    # 连接），而 WAL 是持久属性，启动时设一次后续连接自动继承。
    # fce.db 由 dbreg.connect 对每个可写连接幂等设置，无需在此处理。
    dbreg.enable_wal(library.db_path)

    # 派生文范读 WAV 目录（{article_id}.wav）：TTS 导出后部署放置，不入
    # git。默认随代码仓 data/audio/reading/，生产可用 GRAMMAR_KB_AUDIO_DIR 改指
    audio_dir = _P(dbreg.audio_reading_dir())

    app = FastAPI(
        title="grammar-kb 题库 API",
        version=__version__,
        description="PDF 讲义/教材知识点库的只读查询服务",
        # orjson 序列化：MB 级 JSON 响应（/points 等）比标准 json 快数倍，
        # ensure_ascii=False 原样输出中文（体积还更小）。依赖在 pyproject
        # dependencies 里，部署机同步 pip install 即可
        default_response_class=ORJSONResponse,
    )

    # ---- CORS ----
    raw = os.environ.get("GRAMMAR_KB_CORS_ORIGINS", "*").strip()
    allow_origins = ["*"] if raw == "*" else [o.strip() for o in raw.split(",") if o.strip()]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=allow_origins,
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # ---- 响应压缩：JS/CSS/JSON gzip（bundle 770K → ~250K，2C1G 小机与
    # 公网带宽下的首屏主瓶颈）。音频 wav/mp3 已压缩格式，最低阈值跳过。
    # compresslevel=6：默认 9 对 MB 级 JSON 每响应多花 0.3-0.8s 纯 CPU，
    # 6 的压缩率只差 ~2%，小机上明显更划算
    from fastapi.middleware.gzip import GZipMiddleware
    app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=6)

    # ---- 统一错误响应 ----
    @app.exception_handler(HTTPException)
    async def _http_exc(_, exc):  # noqa: ANN001
        return JSONResponse(
            status_code=exc.status_code,
            content={"code": exc.status_code, "message": str(exc.detail), "data": None},
        )

    @app.exception_handler(Exception)
    async def _unhandled(_, exc):  # noqa: ANN001
        return JSONResponse(
            status_code=500,
            content={"code": 500, "message": f"内部错误: {exc}", "data": None},
        )

    # ---- 认证 ----
    # 白名单路径免登录：根信息、API 文档、登录本身
    _AUTH_OPEN = frozenset({
        "/", "/api-info", "/version", "/docs", "/redoc", "/openapi.json", "/auth/login",
    })
    # 静态前端资源（web/dist 挂载时）：HTML/JS/CSS/字体免登录
    # （analytics-report.html 静态月报已下线公开访问，数据改走
    #  /analytics/summary 鉴权端点）
    _STATIC_PREFIXES = ("/assets/", "/favicon", "/vite.svg",
                        # 词光插画/录音：<img>/<audio> 带不上 Authorization。
                        # 内容是 CC BY 公开素材，不是学生进度。
                        "/atlas-media",)
    guwen_upstream = os.environ.get("GRAMMAR_KB_GUWEN_UPSTREAM", "").strip()
    _AUTH_OPEN_PREFIXES = ("/guwen", "/guwen/") if guwen_upstream else ()
    # 学生角色可访问的 (method, path 前缀)：背单词所需数据 + 提交成绩 + FCE 真题练习
    _STUDENT_ALLOW = (
        ("GET", "/stats"),
        ("GET", "/vocabulary"),
        ("GET", "/vocab-levels"),  # 分层词库（背单词；学生可见范围=教师设定的单词级别）
        ("GET", "/atlas/"),  # 词光词条（插画/录音/例句）；媒体文件走 /atlas-media 免登录
        ("GET", "/atlas-info"),
        ("GET", "/vocab-exams"),  # 学生看自己的考试状态（已过级别/解锁到哪级）
        ("GET", "/dict/"),
        ("GET", "/exams"),
        ("POST", "/exams"),
        ("GET", "/homework"),
        ("GET", "/fce-papers"),
        ("GET", "/fce-papers/"),  # 含 /{id}/audio、/{id}/listening-vocab（听力音频与预习词表）
        ("POST", "/fce-submissions"),
        ("GET", "/fce-submissions"),
        ("GET", "/reading/articles"),
        ("GET", "/reading/audio"),
        ("GET", "/reading/recordings"),
        ("POST", "/reading/recordings"),
        ("POST", "/recite/sessions"),
        ("GET", "/recite/sessions"),
        ("GET", "/recite/wrongbook"),  # 错词本（学生只看自己的）
        ("GET", "/recite/conquered"),  # 已攻克词本分页
        ("GET", "/recite/gloss"),  # 开练前按需补释义（最多 40 词）
        ("GET", "/recite/review-summary"),  # 复习闭环摘要（到期/逾期/攻克/新词额度）
        ("GET", "/recite/progress"),  # 云端逐词进度（出题与看板数据源）
        ("POST", "/recite/progress/sync"),  # 本地历史一次性上云合并
        # 内循环（双循环教学）：学生今日任务/周清单/打卡（user 口径在端点内收窄）
        ("GET", "/plan/today"),
        ("GET", "/plan/week-todo"),
        ("GET", "/plan/my-week"),  # 学生课程表（只读自己本周计划）
        ("GET", "/plan/rules"),  # 完成判定规则（学生只读自己的）
        ("POST", "/plan/day-check"),
        ("POST", "/focus/sessions"),
        ("GET", "/focus/sessions"),  # /{id} 详情学生仍被端点内 _require_teacher 拦 403
        # 专题学习（学生自学手册进度；/topics/{id}/progress 学生只能写自己的行）
        ("GET", "/topics/"),
        ("GET", "/topics-v2"),
        ("PUT", "/topics/"),
        # 泛读馆（结尾斜杠不可省：前缀匹配语义）——上传 POST /library/books 本体不带斜杠，仍仅教师
        ("GET", "/library/books"),
        ("GET", "/library/books/"),
        ("GET", "/library/dict/"),
        ("GET", "/library/prep/"),
        ("GET", "/library/settings"),
        ("POST", "/library/books/"),  # 放行 /{id}/open（其余教师端点内有 _require_teacher 兜底）
        ("PUT", "/library/books/"),   # 放行 /{id}/progress（教师端点内有 _require_teacher 兜底）
        # 录音音频二进制（<audio src> 直连；端点内校验只能听自己的）
        ("GET", "/reading/recordings/"),
        # 视频学习
        ("GET", "/video-study"),
        ("GET", "/video-study/items/"),
        ("POST", "/video-study/retells"),
        ("GET", "/video-study/retells"),
        ("GET", "/video-study/retells/"),
        # NCE2 听力跟读（GET /nce2/submissions 端点内分流：教师=批改队列、
        # 学生=自己；/nce2/submissions/ 含 /{id}/audio，端点内校验本人或教师）
        ("GET", "/nce2/lessons"),
        ("GET", "/nce2/lessons/"),
        ("POST", "/nce2/submissions"),
        ("GET", "/nce2/submissions"),
        ("GET", "/nce2/submissions/"),
        # 句型清单（v3 提升档「句型跟读复述」素材，只读；导入走教师专属
        # /patterns-admin/import，不在此列）
        ("GET", "/patterns"),
        # 微练习（学生拉当日题 + 判分提交；/micro-admin/* 教师专属不在此列）
        ("GET", "/micro/today"),
        ("POST", "/micro/submit"),
        ("GET", "/micro/history"),  # 我的做题记录（按天回看，只读自己）
        ("GET", "/boost/history"),  # ⭐ 提升档案（boost_log 流水，只读自己）
        # 生日祝福（学生只看自己的；日期在端点内按北京时间判断）
        ("GET", "/me/birthday"),
        # 周排行榜与周排位赛（学生只看自己的小组榜并提交自己的排位赛）
        ("GET", "/league/board"),
        ("GET", "/league/history"),
        ("POST", "/league/exam/start"),
        ("POST", "/league/exam/submit"),
        # Non-Fiction FCE 精读短文（学生阅读 + 答题提交）
        ("GET", "/nonfiction/articles"),
        ("POST", "/nonfiction/articles/"),
        # FCE 听力微精听（学生排课门控片段列表、音频、交卷拆坑、复听打卡）
        ("GET", "/fce-micro-listen/clips"),
        ("POST", "/fce-micro-listen/clips/"),
        # FCE 语用微操（固定搭配 + 词形变形）
        ("GET", "/uoe-drills/sets"),
        ("POST", "/uoe-drills/sets/"),
        # 做题 SOP 错题 10 秒断点贴标 + 近 7 天老师批改反馈瀑布流
        ("GET", "/sop/error-tags"),
        ("POST", "/sop/error-tags"),
        ("GET", "/feedback/recent"),
        # FCE 口写 · 思维表达（按孩子开放门控在端点内校验）
        ("GET", "/fce-think/access/me"),
        ("GET", "/fce-think/items"),
        ("GET", "/fce-think/items/"),
        ("POST", "/fce-think/items/"),
        ("GET", "/fce-think/submissions/"),
    )

    @app.middleware("http")
    async def _auth(request, call_next):  # noqa: ANN001
        # CORS 预检放行：本中间件在 CORSMiddleware 外层（后添加者更外），
        # 而浏览器预检 OPTIONS 按规范不带 Authorization——不先放行会被 401
        # 挡死，CORS 等于失效。预检由 CORSMiddleware 直接短路，不会触达端点。
        if request.method == "OPTIONS":
            return await call_next(request)
        path = request.url.path.rstrip("/") or "/"
        if (path in _AUTH_OPEN or path.startswith(_STATIC_PREFIXES)
                or (_AUTH_OPEN_PREFIXES and path.startswith(_AUTH_OPEN_PREFIXES))):
            return await call_next(request)
        auth_header = request.headers.get("Authorization", "")
        token = auth_header[7:].strip() if auth_header.startswith("Bearer ") else ""
        # 二进制媒体端点（如 /reading/recordings/{id}/audio、
        # /fce-papers/{id}/audio/{key}）由 <audio src> 直连——HTML 媒体标签
        # 无法带 Authorization 头，token 走查询参数。仅对 /audio 结尾或
        # /audio/ 下属文件的只读媒体端点开放此通道。
        if not token and ("/audio" in path):
            tail = path.split("/audio", 1)[1]
            if tail == "" or tail.startswith("/"):
                token = request.query_params.get("token", "")
        payload = read_token(token) if token else None
        if payload is None:
            return JSONResponse(
                status_code=401,
                content={"code": 401, "message": "未登录或登录已过期", "data": None},
            )
        request.state.user = payload["user"]
        request.state.role = payload["role"]
        if payload["role"] != "teacher" and not any(
            request.method == m and path.startswith(p) for m, p in _STUDENT_ALLOW
        ):
            return JSONResponse(
                status_code=403,
                content={"code": 403, "message": "该功能仅教师账号可用", "data": None},
            )
        return await call_next(request)

    @app.post("/auth/login")
    def auth_login(rec: LoginIn, request: fastapi.Request):
        client_ip = (request.client.host if request.client else "") or "unknown"
        rate_key = f"{client_ip}:{rec.user}"
        if not login_limiter.check_allowed(rate_key):
            raise HTTPException(status_code=429, detail="登录失败次数过多，请 5 分钟后再试")
        role = users.verify(rec.user, rec.password)
        if role is None:
            login_limiter.record_failure(rate_key)
            raise HTTPException(status_code=401, detail="用户名或密码错误")
        login_limiter.clear(rate_key)
        return _ok({"user": rec.user, "role": role, "token": make_token(rec.user, role)})

    @app.get("/me/birthday")
    def me_birthday(request: fastapi.Request):
        """当前登录用户的生日祝福。非生日 / 教师：birthday 为 false，没有文案。

        ``date`` 是北京日历，前端用它做「弹层每天一次」，不要改用浏览器本地日期。
        """
        user = getattr(request.state, "user", "") or ""
        role = getattr(request.state, "role", "") or ""
        return _ok(greeting_for(user, role))

    # 阅读更多：只读历史查询（阅读器已退役，2026-11 归档 tag
    # archive/readingmore）。GET /readingmore/api/sessions 教师专属，
    # 走统一 Bearer 鉴权，用户身份由 _auth 中间件注入 request.state
    _readingmore._init_db()
    app.include_router(_readingmore._router)

    # ---- 端点 ----
    @app.get("/version", include_in_schema=False)
    def app_version():
        """服务端版本与 git 短 SHA。免登录，供设置中心对照前端构建版本。"""
        return _ok({
            "service": "grammar-kb",
            "version": __version__,
            "git": _git_short(),
        })

    @app.get("/api-info", include_in_schema=False)
    def root():
        """服务信息（原 / 路径，静态前端部署时 / 让给 web/dist）。"""
        return _ok(
            {
                "service": "grammar-kb",
                "version": __version__,
                "git": _git_short(),
                "endpoints": [
                    "POST /auth/login",
                    "GET /stats",
                    "GET /lectures",
                    "GET /lectures/{number}?format=markdown|html",
                    "GET /kp/{id}?format=markdown|html",
                    "GET /search?q=...&category=...&limit=...",
                    "GET /markers?category=时态&tense=...",
                    "GET /relation?type=主将从现",
                    "GET /exam-signals",
                    "GET /exam-signal?signal=时态",
                    "GET /vocabulary?limit=300&min_freq=2",
                    "GET /fce-papers · GET /fce-papers/{test_id}",
                    "GET /homework · GET /homework/{lecture}",
                    "GET/POST /exams · PUT/DELETE /exams/{id}",
                    "GET /micro/today · POST /micro/submit（微练习，教师另见 /micro-admin）",
                    "GET /me/birthday",
                    "GET /docs (Swagger UI)",
                ],
            }
        )

    ctx = AppCtx(
        kbq=kbq, exams=exams, users=users, fce_papers=fce_papers,
        fce_submissions=fce_submissions, reading=reading,
        recite=recite, focus=focus, topics=topics,
        videos=video_study,
        nce2=nce2_study,
        plan=plan, homework_admin=homework_admin, vocab_exam=vocab_exam,
        vocab_paper=vocab_paper, micro=micro,
        league=league, nonfiction=nonfiction,
        fce_micro_listen=fce_micro_listen,
        uoe_drill=uoe_drill, fce_think=fce_think, sop=sop,
        library=library, audio_dir=audio_dir,
    )
    # 注册顺序与拆分前 create_app 内的定义顺序一致（路径重叠时先注册者优先）
    register_query(app, ctx)
    register_atlas(app, ctx)
    register_vocab(app, ctx)
    register_practice(app, ctx)
    register_study(app, ctx)
    register_plan(app, ctx)
    register_video(app, ctx)
    # NCE2 听力跟读（课文清单/打点/跟读批改；置于 video 之后，无路径重叠）
    register_nce2(app, ctx)
    register_library(app, ctx)
    # 学情月报（教师端聚合，dbreg 四库只读 + 300s TTL 缓存）
    register_analytics(app, ctx)
    # 微练习（学生每日 3 题 + 教师题库管理）
    register_micro(app, ctx)
    # 周排行榜 + 周排位赛（学生小组榜 + 教师调控）
    register_league(app, ctx)
    # Non-Fiction FCE 精读短文
    register_nonfiction(app, ctx)
    # FCE 听力微精听
    register_fce_micro_listen(app, ctx)
    # FCE 语用微操（固定搭配 / 词形变形）
    register_fce_uoe_drill(app, ctx)
    # FCE 口写 · 思维表达
    register_fce_think(app, ctx)
    # 做题 SOP 错题断点贴标与教师审计
    register_sop(app, ctx)

    # 可选：/guwen 反向代理（生产配置 GRAMMAR_KB_GUWEN_UPSTREAM=http://127.0.0.1:8765 时开启，消除线上脏工作区）
    if guwen_upstream:
        import httpx as _httpx
        from starlette.responses import Response as _ProxyResponse

        @app.api_route("/guwen", methods=["GET"], include_in_schema=False)
        @app.api_route(
            "/guwen/{path:path}",
            methods=["GET", "POST", "PUT", "DELETE", "PATCH"],
            include_in_schema=False,
        )
        async def _guwen_proxy(request: fastapi.Request, path: str = ""):
            url = "/" + path
            try:
                async with _httpx.AsyncClient(base_url=guwen_upstream, timeout=30) as cli:
                    r = await cli.request(
                        request.method,
                        url,
                        headers={
                            k: v for k, v in request.headers.items()
                            if k.lower() not in ("host", "content-length")
                        },
                        params=dict(request.query_params),
                        content=await request.body(),
                    )
                    skip = {"content-encoding", "content-length", "transfer-encoding", "connection"}
                    return _ProxyResponse(
                        r.content,
                        status_code=r.status_code,
                        headers={k: v for k, v in r.headers.items() if k.lower() not in skip},
                        media_type=r.headers.get("content-type"),
                    )
            except Exception as exc:
                import logging
                logging.getLogger("grammar_kb").exception("guwen proxy error: %s", exc)
                return JSONResponse({"detail": "guwen upstream unavailable"}, status_code=502)

    # ---- 静态前端（可选）：web/dist 构建产物由本进程直接服务 ----
    # 前端以 /api 调后端；开发期走 Vite 代理（剥前缀），部署期由下面
    # 的中间件承担同样的剥前缀工作，无需 nginx。GRAMMAR_KB_STATIC=0 关闭。
    web_dist = ROOT / "web" / "dist"
    serve_static = os.environ.get("GRAMMAR_KB_STATIC", "1") != "0" and web_dist.is_dir()
    if serve_static:

        @app.middleware("http")
        async def _strip_api_prefix(request, call_next):  # noqa: ANN001
            if request.url.path.startswith("/api/"):
                request.scope["path"] = request.url.path[4:]
            return await call_next(request)

        from fastapi.staticfiles import StaticFiles
        from fastapi.responses import FileResponse as _IndexFileResponse

        @app.get("/", include_in_schema=False)
        def _index():
            # 入口页禁缓存：index.html 引用按内容 hash 命名的 JS/CSS，资源可
            # 长缓存，但入口本身若被浏览器启发式缓存，发版后用户会一直加载
            # 旧 bundle（多次「线上已修好、用户仍报旧错」的根源）
            resp = _IndexFileResponse(web_dist / "index.html")
            resp.headers["Cache-Control"] = "no-cache"
            return resp

        # （/readingmore/ 杂志阅读器静态页已退役，2026-11 归档 tag
        #  archive/readingmore；无尾斜杠 307 重定向的注意事项随页删除）

        # 静态资源长缓存：vite 产物文件名带内容 hash（index-xxxx.js），
        # 内容变则名变——可安全 immutable 一年；index.html 已显式 no-cache
        from starlette.staticfiles import StaticFiles as _SM, NotModifiedResponse as _NMR  # noqa: F401
        _web_mount = StaticFiles(directory=web_dist, html=True)

        class _CachedStatic(_web_mount.__class__):
            def file_response(self, full_path, *args, **kwargs):  # noqa: ANN002, ANN003
                resp = super().file_response(full_path, *args, **kwargs)
                # HTML 无 hash 文件名（如旧版杂志页、报表类页面），
                # immutable 一年会让用户发版后一直加载旧页面——一律 no-cache；
                # 带 hash 的 JS/CSS/PDF 等其余资源仍长缓存。304 无响应体，
                # 缓存语义跟随首次 200，无需特判
                if str(full_path).endswith(".html"):
                    resp.headers["Cache-Control"] = "no-cache"
                else:
                    resp.headers.setdefault("Cache-Control", "public, max-age=31536000, immutable")
                return resp

        app.mount("/", _CachedStatic(directory=web_dist, html=True), name="web")
    else:

        @app.get("/", include_in_schema=False)
        def _root_fallback():
            return root()

    return app


# 模块级单例（供 `uvicorn grammar_kb.server:app` 使用，走默认库）
try:
    app = create_app()
except Exception:  # 未安装 fastapi 或默认库不可用时仍可 import 本模块
    app = None


def run_app(
    host: str = "127.0.0.1",
    port: int = 8000,
    db_path: Optional[str] = None,
    exam_db_path: Optional[str] = None,
) -> None:
    import uvicorn

    uvicorn.run(create_app(db_path, exam_db_path), host=host, port=port)


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(prog="grammar-kb-server", description="grammar-kb HTTP 服务")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--db", default=None, help="数据库路径（默认 data/grammar.db 或 $GRAMMAR_KB_DB）")
    parser.add_argument(
        "--exam-db",
        default=None,
        help="作业成绩库路径（默认 $GRAMMAR_KB_EXAM_DB，否则 data/exam.db）",
    )
    args = parser.parse_args()
    run_app(host=args.host, port=args.port, db_path=args.db, exam_db_path=args.exam_db)
