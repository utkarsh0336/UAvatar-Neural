"""Saved conversations (API_Design_UI.md section 4). Rules:
- Saved only by explicit user action, from the server's finalized turns of the user's own live session.
- Repeat Save replaces the saved copy (optimistic `expected_version`); rename needs If-Match: <version>.
- Delete is permanent (messages + resume links cascade) and invalidates live sessions resumed from it, so a stale
  session can never re-save (resurrect) it. Resume restores at most RESTORE_TURNS prior turns into a fresh worker;
  new turns stay unsaved until the next explicit Save. No global AI memory: nothing is shared across conversations."""
import asyncio
import base64
import time
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Header, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.api.deps import current_user, get_db, require_csrf
from app.api.v1 import sessions as S
from app.core.errors import ApiError
from app.db.models import AvatarSession, Conversation, ConversationResume, Message, User

router = APIRouter(prefix="/conversations", tags=["conversations"])
RESTORE_TURNS = 20
_IDEM: dict[tuple[str, str], tuple[dict, float]] = {}


def now() -> datetime:
    return datetime.now(timezone.utc)


def own(db: Session, cid: str, user: User) -> Conversation:
    try:
        c = db.get(Conversation, uuid.UUID(cid))
    except ValueError:
        c = None
    if c is None or c.user_id != user.id:
        raise ApiError(404, "RESOURCE_NOT_FOUND", "Conversation not found")
    return c


def live_for(sid: str, user: User) -> S.LiveSession:
    s = S.LIVE.get(sid)
    if s is None or s.user_id != str(user.id):
        raise ApiError(404, "RESOURCE_NOT_FOUND", "Session not found")
    return s


def snapshot(s: S.LiveSession, expected_last_turn_id: str | None) -> list[dict]:
    turns = [t for t in s.turns if t["content"].strip()]
    if not turns:
        raise ApiError(409, "SESSION_STATE_CONFLICT", "Nothing to save yet")
    if expected_last_turn_id and turns[-1]["id"] != expected_last_turn_id:
        raise ApiError(409, "SESSION_STATE_CONFLICT", "The conversation changed; save again")
    return turns


def write_messages(db: Session, c: Conversation, turns: list[dict]) -> None:
    db.execute(delete(Message).where(Message.conversation_id == c.id))
    for i, t in enumerate(turns):
        db.add(Message(conversation_id=c.id, sequence_number=i, role=t["role"], content=t["content"][:20000], language=t.get("language") or "en"))


def idem(user: User, key: str | None):
    t = time.time()
    for k in [k for k, v in _IDEM.items() if v[1] < t]:
        _IDEM.pop(k)
    return _IDEM.get((str(user.id), key))[0] if key and (str(user.id), key) in _IDEM else None


class SaveNew(BaseModel):
    avatar_session_id: str
    title: str | None = Field(default=None, max_length=120)
    expected_last_turn_id: str | None = None


class SaveAgain(BaseModel):
    avatar_session_id: str
    expected_version: int
    expected_last_turn_id: str | None = None


class Rename(BaseModel):
    title: str = Field(min_length=1, max_length=120)


class ResumeIn(BaseModel):
    mode: str = "voice"


def default_title(turns: list[dict]) -> str:
    first = next((t["content"] for t in turns if t["role"] == "user"), "Conversation with Nancy")
    return (first[:60] + ("…" if len(first) > 60 else "")).strip() or "Conversation with Nancy"


@router.get("")
def list_(user: User = Depends(current_user), db: Session = Depends(get_db), limit: int = Query(20, ge=1, le=100), cursor: str | None = None):
    q = select(Conversation).where(Conversation.user_id == user.id)
    if cursor:
        try:
            ts, cid = base64.urlsafe_b64decode(cursor.encode()).decode().split("|")
            q = q.where((Conversation.updated_at, Conversation.id) < (datetime.fromisoformat(ts), uuid.UUID(cid)))
        except Exception:  # noqa: BLE001
            raise ApiError(422, "INVALID_INPUT", "Bad cursor")
    rows = db.scalars(q.order_by(Conversation.updated_at.desc(), Conversation.id.desc()).limit(limit + 1)).all()
    nxt = None
    if len(rows) > limit:
        last = rows[limit - 1]
        nxt = base64.urlsafe_b64encode(f"{last.updated_at.isoformat()}|{last.id}".encode()).decode()
        rows = rows[:limit]
    return {"items": [{"id": str(c.id), "title": c.title, "version": c.version, "updated_at": c.updated_at.isoformat()} for c in rows], "next_cursor": nxt}


@router.post("", status_code=201)
def save_new(body: SaveNew, user: User = Depends(require_csrf), db: Session = Depends(get_db), idempotency_key: str | None = Header(default=None)):
    if (prev := idem(user, idempotency_key)) is not None:
        return prev
    s = live_for(body.avatar_session_id, user)
    if s.conversation_id:                     # this session already has a saved copy: use repeat Save
        raise ApiError(409, "SESSION_STATE_CONFLICT", "Already saved; use Save again", conversation_id=s.conversation_id)
    turns = snapshot(s, body.expected_last_turn_id)
    c = Conversation(user_id=user.id, title=(body.title or "").strip() or default_title(turns))
    db.add(c)
    db.flush()
    write_messages(db, c, turns)
    db.commit()
    s.conversation_id = str(c.id)
    out = {"id": str(c.id), "version": c.version, "saved_at": c.saved_at.isoformat()}
    if idempotency_key:
        _IDEM[(str(user.id), idempotency_key)] = (out, time.time() + 600)
    return out


@router.post("/{cid}/save")
def save_again(cid: str, body: SaveAgain, user: User = Depends(require_csrf), db: Session = Depends(get_db), idempotency_key: str | None = Header(default=None)):
    if (prev := idem(user, idempotency_key)) is not None:
        return prev
    c = own(db, cid, user)
    s = live_for(body.avatar_session_id, user)
    if s.conversation_id != cid:
        raise ApiError(409, "SESSION_STATE_CONFLICT", "This session belongs to a different conversation")
    turns = snapshot(s, body.expected_last_turn_id)
    n = db.execute(update(Conversation).where(Conversation.id == c.id, Conversation.version == body.expected_version)
                   .values(version=Conversation.version + 1, saved_at=now(), updated_at=now())).rowcount
    if n != 1:
        raise ApiError(409, "CONVERSATION_VERSION_CONFLICT", "Saved elsewhere meanwhile; reload before saving")
    write_messages(db, c, turns)
    db.commit()
    db.refresh(c)
    out = {"id": str(c.id), "version": c.version, "saved_at": c.saved_at.isoformat()}
    if idempotency_key:
        _IDEM[(str(user.id), idempotency_key)] = (out, time.time() + 600)
    return out


@router.get("/{cid}")
def read(cid: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    c = own(db, cid, user)
    msgs = db.scalars(select(Message).where(Message.conversation_id == c.id).order_by(Message.sequence_number)).all()
    return {"id": str(c.id), "title": c.title, "version": c.version, "updated_at": c.updated_at.isoformat(),
            "messages": [{"id": str(m.id), "sequence_number": m.sequence_number, "role": m.role, "content": m.content,
                          "language": m.language, "created_at": m.created_at.isoformat()} for m in msgs]}


@router.patch("/{cid}")
def rename(cid: str, body: Rename, user: User = Depends(require_csrf), db: Session = Depends(get_db), if_match: str | None = Header(default=None)):
    c = own(db, cid, user)
    try:
        v = int((if_match or "").strip('"W/ '))
    except ValueError:
        raise ApiError(428, "PRECONDITION_REQUIRED", "If-Match: <version> is required")
    n = db.execute(update(Conversation).where(Conversation.id == c.id, Conversation.version == v)
                   .values(title=body.title.strip(), version=Conversation.version + 1, updated_at=now())).rowcount
    if n != 1:
        raise ApiError(409, "CONVERSATION_VERSION_CONFLICT", "Changed elsewhere; reload and try again")
    db.commit()
    db.refresh(c)
    return {"id": str(c.id), "title": c.title, "version": c.version}


@router.delete("/{cid}", status_code=204)
def remove(cid: str, user: User = Depends(require_csrf), db: Session = Depends(get_db)):
    c = own(db, cid, user)
    for s in S.LIVE.values():                 # invalidate resumed contexts first: no stale re-save
        if s.conversation_id == cid:
            s.conversation_id = None
            s.deleted_from = cid
            s.turns = [t for t in s.turns if not t.get("restored")]
    db.delete(c)                              # messages + resume links cascade (FK ON DELETE CASCADE)
    db.commit()
    return Response(status_code=204)


@router.post("/{cid}/resume", status_code=201)
async def resume(cid: str, body: ResumeIn, user: User = Depends(require_csrf), db: Session = Depends(get_db)):
    c = own(db, cid, user)
    msgs = db.scalars(select(Message).where(Message.conversation_id == c.id).order_by(Message.sequence_number)).all()
    if body.mode == "video":
        raise ApiError(503, "AVATAR_CAPACITY_UNAVAILABLE", "Live video is not available yet; voice-only mode is available.", fallback_available=True)
    s = S.open_session(user, db)
    s.conversation_id = str(c.id)
    s.turns = [{"id": f"r{m.sequence_number}", "role": m.role, "content": m.content, "language": m.language, "restored": True} for m in msgs]
    s.restore = [{"role": t["role"], "content": t["content"]} for t in s.turns[-RESTORE_TURNS:]]
    db.add(ConversationResume(conversation_id=c.id, avatar_session_id=uuid.UUID(s.id)))
    db.commit()
    asyncio.get_running_loop().create_task(s.start())
    return {**S.out(s), "conversation_id": str(c.id), "restored_turns": len(s.restore)}
