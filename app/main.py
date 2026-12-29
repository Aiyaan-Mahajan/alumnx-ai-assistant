"""Web server: chat API, dashboard API and static pages."""
import hashlib
import hmac
import logging
import secrets
import threading
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Cookie, Depends, FastAPI, File, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import delete, select, update

from . import agent, analytics, config, db, llm, resume, sentiment
from .db import Conversation, Feedback, LLMCall, Message, User, session

logging.basicConfig(level=logging.INFO)
for noisy in ("httpx", "httpx2", "httpcore", "mcp", "google_genai"):
    logging.getLogger(noisy).setLevel(logging.WARNING)  # request logs would print the secret MCP link
log = logging.getLogger(__name__)
STATIC = Path(__file__).parent / "static"
SECRET = (config.SECRET_KEY or secrets.token_hex(32)).encode()
ADMIN_HOURS = 12
_sentiment_lock = threading.Lock()


def run_sentiment() -> None:
    if _sentiment_lock.acquire(blocking=False):
        try:
            sentiment.evaluate_pending()
        except Exception:
            log.exception("Sentiment check failed")
        finally:
            _sentiment_lock.release()


def _sentiment_loop(stop: threading.Event) -> None:
    while not stop.wait(60):
        run_sentiment()


@asynccontextmanager
async def lifespan(_: FastAPI):
    db.init()
    for name in ("GEMINI_API_KEY", "ALUMNX_MCP_URL", "ADMIN_PASSWORD", "SECRET_KEY"):
        if not getattr(config, name):
            log.warning("%s is not set", name)
    stop = threading.Event()
    threading.Thread(target=_sentiment_loop, args=(stop,), daemon=True).start()
    yield
    stop.set()


app = FastAPI(title="Alumnx AI Labs Assistant", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["Content-Security-Policy"] = ("default-src 'self'; style-src 'self' 'unsafe-inline'; "
                                                   "img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'")
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


# ---------- limits and identity ----------

_recent: dict[str, deque] = defaultdict(deque)


def limit(key: str, per_minute: int) -> None:
    """In-memory limiter: correct for the single server process this app runs as."""
    current = time.monotonic()
    if len(_recent) > 10_000:
        for k in [k for k, v in _recent.items() if not v or v[-1] < current - 60]:
            del _recent[k]
    hits = _recent[key]
    while hits and hits[0] < current - 60:
        hits.popleft()
    if len(hits) >= per_minute:
        raise HTTPException(429, "You're sending messages quickly. Please wait a minute and try again.")
    hits.append(current)


def set_cookie(response: Response, name: str, value: str, seconds: int) -> None:
    response.set_cookie(name, value, max_age=seconds, httponly=True, secure=config.COOKIE_SECURE, samesite="lax")


def current_user(response: Response, uid: Annotated[str | None, Cookie()] = None) -> str:
    """A long random cookie recognises a returning browser, so nobody has to sign up to try the app."""
    with session() as s:
        if uid and s.get(User, uid):
            return uid
        user = User(memory=[])
        s.add(user)
        s.flush()
        set_cookie(response, "uid", user.id, 180 * 86400)
        return user.id


UserId = Annotated[str, Depends(current_user)]


def own_conversation(conversation_id: str, user_id: UserId) -> str:
    with session() as s:
        conv = s.get(Conversation, conversation_id)
        if not conv or conv.user_id != user_id:
            raise HTTPException(404, "Conversation not found")
    return conversation_id


OwnConversation = Annotated[str, Depends(own_conversation)]


def limit_ai(request: Request, user_id: UserId) -> None:
    limit(f"user:{user_id}", config.MESSAGES_PER_MINUTE)
    limit(f"ip:{request.client.host if request.client else '?'}", config.MESSAGES_PER_MINUTE * 4)


# ---------- chat ----------

class NewMessage(BaseModel):
    text: str = Field(min_length=1, max_length=config.MAX_MESSAGE_CHARS)


class NewRating(BaseModel):
    rating: Literal["happy", "neutral", "not_happy"]


def message_json(m: Message, usage: dict | None = None, rating: str | None = None) -> dict:
    return {"id": m.id, "role": m.role, "text": m.text, "payload": m.payload or {},
            "created_at": m.created_at.isoformat(), "usage": usage, "rating": rating}


@app.get("/api/conversations")
def list_conversations(user_id: UserId):
    with session() as s:
        rows = s.scalars(select(Conversation).where(Conversation.user_id == user_id)
                         .order_by(Conversation.updated_at.desc()).limit(100)).all()
        profile = s.get(User, user_id).resume_profile
    return {"conversations": [{"id": c.id, "title": c.title, "updated_at": c.updated_at.isoformat()} for c in rows],
            "resume_on_file": bool(profile)}


@app.post("/api/conversations")
def create_conversation(user_id: UserId):
    limit(f"new:{user_id}", 20)
    with session() as s:
        conv = Conversation(user_id=user_id)
        s.add(conv)
        s.flush()
        return {"id": conv.id, "title": conv.title, "updated_at": conv.updated_at.isoformat()}


@app.get("/api/conversations/{conversation_id}")
def get_conversation(conversation_id: OwnConversation):
    with session() as s:
        messages = s.scalars(select(Message).where(Message.conversation_id == conversation_id).order_by(Message.id)).all()
        calls = s.scalars(select(LLMCall).where(LLMCall.conversation_id == conversation_id)).all()
        ratings = dict(s.execute(select(Feedback.message_id, Feedback.rating).where(
            Feedback.conversation_id == conversation_id, Feedback.source == "human")).all())
    by_query = analytics._group(calls, "query_id")
    return {"messages": [message_json(m, analytics.usage_of(by_query[m.query_id]) if m.role == "assistant" else None,
                                      ratings.get(m.id)) for m in messages],
            "usage": analytics.usage_of(calls)}


def answer(conversation_id: str, text: str, payload: dict, handler) -> dict:
    """Save the question, run the agent, save the reply. Failures become a friendly reply, never a lost message."""
    with session() as s:
        question = Message(conversation_id=conversation_id, role="user", text=text, payload=payload)
        s.add(question)
        conv = s.get(Conversation, conversation_id)
        conv.updated_at = db.now()
        if conv.title == "New chat":
            conv.title = text[:57] + "…" if len(text) > 58 else text
        s.flush()
        title = conv.title
    try:
        reply = handler(question.id)
    except resume.ResumeError as e:
        reply = agent.Reply(str(e), category="job_opportunities")
    except llm.BudgetExceeded:
        reply = agent.Reply("I've reached today's usage limit. Please come back tomorrow, or write to support@alumnx.com.",
                            {"error": True})
    except llm.LLMError as e:
        log.warning("Reply failed: %s", e)
        reply = agent.Reply("Sorry, I couldn't answer just now. Please try again in a moment.", {"error": True})
    except Exception:
        log.exception("Unexpected failure while answering")
        reply = agent.Reply("Sorry, something went wrong on my side. Please try again.", {"error": True})
    with session() as s:
        message = Message(conversation_id=conversation_id, role="assistant", text=reply.text, payload=reply.payload,
                          answered=reply.answered, query_id=question.id)
        s.add(message)
        s.get(Message, question.id).category = reply.category
        s.get(Conversation, conversation_id).updated_at = db.now()
        s.flush()
        calls = s.scalars(select(LLMCall).where(LLMCall.query_id == question.id)).all()
        return {"question": message_json(question), "reply": message_json(message, analytics.usage_of(calls)),
                "title": title}


@app.post("/api/conversations/{conversation_id}/messages", dependencies=[Depends(limit_ai)])
def send_message(conversation_id: OwnConversation, user_id: UserId, body: NewMessage):
    text = body.text.strip()
    if not text:
        raise HTTPException(422, "Please type a message.")
    return answer(conversation_id, text, {}, lambda qid: agent.handle_message(user_id, conversation_id, qid, text))


@app.post("/api/conversations/{conversation_id}/resume", dependencies=[Depends(limit_ai)])
def upload_resume(conversation_id: OwnConversation, user_id: UserId, file: Annotated[UploadFile, File()]):
    name = Path(file.filename or "resume").name[:80]
    data = file.file.read(config.MAX_RESUME_BYTES + 1)  # kept in memory only, never saved
    return answer(conversation_id, name, {"file": {"name": name, "size": len(data)}},
                  lambda qid: agent.handle_resume(user_id, conversation_id, qid, resume.extract_text(name, data)))


@app.put("/api/messages/{message_id}/feedback")
def rate(message_id: int, body: NewRating, user_id: UserId):
    with session() as s:
        message = s.get(Message, message_id)
        if not message or message.role != "assistant" or s.get(Conversation, message.conversation_id).user_id != user_id:
            raise HTTPException(404, "Message not found")
        s.execute(delete(Feedback).where(Feedback.message_id == message_id, Feedback.source == "human"))
        s.add(Feedback(conversation_id=message.conversation_id, message_id=message_id, source="human", rating=body.rating))
    return {"rating": body.rating}


@app.delete("/api/me")
def delete_my_data(user_id: UserId, response: Response):
    """Remove chats, resume profile, memory and ratings. Token counts stay, with no link to the person."""
    with session() as s:
        ids = select(Conversation.id).where(Conversation.user_id == user_id)
        s.execute(update(LLMCall).where(LLMCall.conversation_id.in_(ids)).values(conversation_id=None, query_id=None),
                  execution_options={"synchronize_session": False})
        for table in (Feedback, Message):
            s.execute(delete(table).where(table.conversation_id.in_(ids)), execution_options={"synchronize_session": False})
        s.execute(delete(Conversation).where(Conversation.user_id == user_id))
        s.execute(delete(User).where(User.id == user_id))
    response.delete_cookie("uid")
    return {"deleted": True}


# ---------- dashboard ----------

class Login(BaseModel):
    password: str = Field(max_length=200)


def sign(expires: int) -> str:
    # The password is part of the key, so changing it signs everyone out.
    key = SECRET + config.ADMIN_PASSWORD.encode()
    return f"{expires}.{hmac.new(key, str(expires).encode(), hashlib.sha256).hexdigest()}"


def require_admin(admin: Annotated[str | None, Cookie()] = None) -> None:
    expires = (admin or "").split(".")[0]
    if not (config.ADMIN_PASSWORD and expires.isascii() and expires.isdigit() and int(expires) > time.time()
            and hmac.compare_digest(sign(int(expires)).encode(), admin.encode())):
        raise HTTPException(401, "Please sign in")


@app.post("/api/admin/login")
def admin_login(body: Login, request: Request, response: Response):
    limit(f"login:{request.client.host if request.client else '?'}", 10)
    if not config.ADMIN_PASSWORD or not hmac.compare_digest(body.password.encode(), config.ADMIN_PASSWORD.encode()):
        raise HTTPException(401, "Wrong password")
    set_cookie(response, "admin", sign(int(time.time()) + ADMIN_HOURS * 3600), ADMIN_HOURS * 3600)
    return {"ok": True}


@app.get("/api/admin/overview", dependencies=[Depends(require_admin)])
def admin_overview(days: Annotated[int, Query(ge=1, le=90)] = 7):
    # Free hosts pause idle servers, so also catch up on sentiment when someone opens the dashboard.
    threading.Thread(target=run_sentiment, daemon=True).start()
    return analytics.overview(days)


@app.get("/api/admin/conversations/{conversation_id}", dependencies=[Depends(require_admin)])
def admin_conversation(conversation_id: str):
    detail = analytics.conversation_detail(conversation_id)
    if not detail:
        raise HTTPException(404, "Conversation not found")
    return detail


# ---------- pages ----------

@app.get("/")
def chat_page():
    return FileResponse(STATIC / "index.html")


@app.get("/dashboard")
def dashboard_page():
    return FileResponse(STATIC / "dashboard.html")


@app.get("/healthz")
def health():
    return {"ok": True}
