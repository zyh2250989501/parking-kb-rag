import json
import logging
from dataclasses import asdict
from pathlib import Path
from time import perf_counter
from typing import Iterator

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

from parking_kb.api.admin import (
    AdminService,
    DeleteUnavailable,
    DocumentNotFound,
    ReindexBusy,
    ReindexUnavailable,
    UploadConflict,
    UploadRejected,
)
from parking_kb.api.auth import (
    SESSION_COOKIE,
    SESSION_MAX_AGE,
    AdminAuth,
    admin_dependency,
    is_authenticated,
)
from parking_kb.api.limits import ChatLimits, ConcurrencyGuard, RateLimiter
from parking_kb.generate.schema import AnswerGenerator
from parking_kb.index.store import ChunkStore
from parking_kb.retrieve.hybrid import HybridRetriever

STATIC_DIR = Path(__file__).resolve().parent / "static"
logger = logging.getLogger(__name__)
# 超过这个长度的提问基本不是真在问问题，按注入或误贴处理。
MAX_QUESTION_CHARS = 500


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=MAX_QUESTION_CHARS)

    @field_validator("question")
    @classmethod
    def strip_question(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("question must not be blank")
        return value


class LoginBody(BaseModel):
    username: str = ""
    password: str = ""


class ChatResponse(BaseModel):
    answer: str
    citations: list[dict]
    abstained: bool
    latency_ms: int


class ChatService:
    def __init__(
        self,
        retriever: HybridRetriever,
        generator: AnswerGenerator,
        store: ChunkStore,
    ):
        self.retriever = retriever
        self.generator = generator
        self.store = store

    def _response(
        self, result, candidates, started: float
    ) -> ChatResponse:
        by_chunk = {
            candidate.chunk.chunk_id: candidate.chunk for candidate in candidates
        }
        citations = []
        for citation in result.citations:
            data = asdict(citation)
            chunk = by_chunk.get(citation.chunk_id)
            data["text"] = chunk.text if chunk else ""
            citations.append(data)
        return ChatResponse(
            answer=result.answer,
            citations=citations,
            abstained=result.abstained,
            latency_ms=int((perf_counter() - started) * 1000),
        )

    def chat(self, question: str) -> ChatResponse:
        started = perf_counter()
        candidates = self.retriever.retrieve(question)
        result = self.generator.generate(question, candidates)
        return self._response(result, candidates, started)

    def chat_stream(self, question: str) -> Iterator[dict]:
        """SSE 事件流：status → token… → done。

        先发 status，是为了让前端在检索的两秒里就有东西可显示，
        而不是对着空白等整段答案。
        """
        started = perf_counter()
        yield {"event": "status", "data": {"stage": "retrieving"}}
        candidates = self.retriever.retrieve(question)
        yield {"event": "status", "data": {"stage": "generating"}}

        if hasattr(self.generator, "generate_stream"):
            result = None
            for kind, payload in self.generator.generate_stream(question, candidates):
                if kind == "token":
                    yield {"event": "token", "data": {"text": payload}}
                else:
                    result = payload
        else:
            result = self.generator.generate(question, candidates)

        yield {
            "event": "done",
            "data": self._response(result, candidates, started).model_dump(),
        }


def create_app(
    service: ChatService,
    admin: AdminService | None = None,
    auth: AdminAuth | None = None,
    limits: ChatLimits | None = None,
) -> FastAPI:
    app = FastAPI(title="智慧停车知识库问答")
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    guard = Depends(admin_dependency(auth))

    limits = limits or ChatLimits()
    limiter = RateLimiter(limits.per_minute)
    slots = ConcurrencyGuard(limits.max_concurrent)
    # 测试要占住槽位验证排队逻辑，从这里拿。
    app.state.chat_slots = slots

    def throttle(http_request: Request) -> None:
        if not limiter.allow(_client_ip(http_request)):
            logger.warning("限流 ip=%s", _client_ip(http_request))
            raise HTTPException(status_code=429, detail="提问太频繁，请稍后再试")

    def take_slot(ip: str) -> None:
        if not slots.acquire(limits.wait_seconds):
            logger.warning("并发已满 ip=%s", ip)
            raise HTTPException(status_code=503, detail="当前提问的人较多，请稍后再试")

    def log_chat(ip: str, question: str, started: float, status: str) -> None:
        logger.info(
            "问答 ip=%s 字数=%d 状态=%s 耗时=%dms",
            ip,
            len(question),
            status,
            int((perf_counter() - started) * 1000),
        )

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/catalog")
    def catalog() -> FileResponse:
        return FileResponse(STATIC_DIR / "catalog.html")

    @app.get("/admin")
    def admin_page(request: Request):
        # 页面用跳转不用 401：浏览器直接打开时，401 的 JSON 会被当成纯文本乱码显示。
        if not is_authenticated(request, auth):
            return RedirectResponse("/admin/login", status_code=303)
        return FileResponse(STATIC_DIR / "admin.html")

    @app.get("/admin/login")
    def login_page(request: Request):
        if is_authenticated(request, auth):
            return RedirectResponse("/admin", status_code=303)
        return FileResponse(STATIC_DIR / "login.html")

    @app.post("/admin/login")
    def login(body: LoginBody):
        if auth is None:
            return JSONResponse({"ok": True})
        if not auth.enabled:
            raise HTTPException(status_code=503, detail="未配置管理口令，管理功能已关闭")
        if not auth.verify(body.username, body.password):
            raise HTTPException(status_code=401, detail="用户名或口令不正确")
        response = JSONResponse({"ok": True})
        response.set_cookie(
            SESSION_COOKIE,
            auth.session_token(),
            max_age=SESSION_MAX_AGE,
            httponly=True,
            samesite="lax",
            # 只管 /admin 下的路径，别让 Cookie 跟着问答请求一起发。
            path="/admin",
        )
        return response

    @app.post("/admin/logout")
    def logout():
        # 不加守卫：会话已过期的人也得能把自己那点残留清掉。
        response = JSONResponse({"ok": True})
        response.delete_cookie(SESSION_COOKIE, path="/admin")
        return response

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok"}

    @app.get("/documents")
    def documents() -> list[dict]:
        return [asdict(meta) for meta in service.store.list_documents()]

    @app.get("/documents/{doc_id}")
    def document_detail(doc_id: str) -> dict:
        meta = service.store.get_document(doc_id)
        if meta is None:
            raise HTTPException(status_code=404, detail="文档不存在")
        chunks = service.store.get_chunks_by_doc(doc_id)
        return {
            "document": asdict(meta),
            "chunks": [
                {
                    "chunk_id": item.chunk_id,
                    "section_path": item.section_path,
                    "page_start": item.page_start,
                    "page_end": item.page_end,
                    "text": item.text,
                }
                for item in chunks
            ],
        }

    if admin is not None:

        @app.get("/admin/status", dependencies=[guard])
        def admin_status() -> dict:
            return admin.status()

        @app.get("/admin/documents", dependencies=[guard])
        def admin_documents() -> dict:
            return admin.documents()

        @app.put("/admin/documents/{filename}", dependencies=[guard])
        async def upload_document(filename: str, request: Request) -> dict:
            try:
                return admin.save_upload(filename, await request.body())
            except UploadConflict as exc:
                raise HTTPException(status_code=409, detail=str(exc)) from exc
            except UploadRejected as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc

        @app.delete("/admin/documents/{filename:path}", dependencies=[guard])
        def delete_document(filename: str) -> dict:
            try:
                return admin.delete_document(filename)
            except DocumentNotFound as exc:
                raise HTTPException(status_code=404, detail=str(exc)) from exc
            except UploadRejected as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            except DeleteUnavailable as exc:
                raise HTTPException(status_code=503, detail=str(exc)) from exc
            except ReindexBusy as exc:
                raise HTTPException(status_code=409, detail=str(exc)) from exc

        @app.post("/admin/reindex", dependencies=[guard])
        def reindex() -> dict:
            try:
                return admin.run_reindex()
            except ReindexUnavailable as exc:
                raise HTTPException(status_code=503, detail=str(exc)) from exc
            except ReindexBusy as exc:
                raise HTTPException(status_code=409, detail=str(exc)) from exc
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/chat", response_model=ChatResponse, dependencies=[Depends(throttle)])
    def chat(request: ChatRequest, http_request: Request) -> ChatResponse:
        ip = _client_ip(http_request)
        take_slot(ip)
        started = perf_counter()
        try:
            result = service.chat(request.question)
        except Exception:
            log_chat(ip, request.question, started, "失败")
            raise
        finally:
            slots.release()
        log_chat(ip, request.question, started, "成功")
        return result

    @app.post("/chat/stream", dependencies=[Depends(throttle)])
    def chat_stream(request: ChatRequest, http_request: Request) -> StreamingResponse:
        ip = _client_ip(http_request)
        take_slot(ip)
        started = perf_counter()

        def events() -> Iterator[str]:
            try:
                for event in service.chat_stream(request.question):
                    payload = json.dumps(event["data"], ensure_ascii=False)
                    yield f"event: {event['event']}\ndata: {payload}\n\n"
            except Exception:
                log_chat(ip, request.question, started, "失败")
                raise
            finally:
                # 客户端中途断开也会走到这里，槽位必须还回去。
                slots.release()
            log_chat(ip, request.question, started, "成功")

        return StreamingResponse(events(), media_type="text/event-stream")

    return app
