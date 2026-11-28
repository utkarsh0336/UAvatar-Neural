from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import current_user, get_db, require_csrf
from app.db.models import User, UserPreferences

router = APIRouter(prefix="/users", tags=["users"])


class ProfileIn(BaseModel):
    display_name: str = Field(min_length=1, max_length=80)


class PrefsIn(BaseModel):
    language: Literal["en", "hi"] | None = None
    captions_enabled: bool | None = None
    reduced_motion: bool | None = None
    voice: Literal["anika", "jade"] | None = None


def profile(u: User) -> dict:
    return {"id": str(u.id), "email": u.email, "display_name": u.display_name, "created_at": u.created_at.isoformat()}


def prefs(db: Session, user: User) -> UserPreferences:
    p = db.get(UserPreferences, user.id)
    if p is None:                      # e.g. accounts created before preferences existed
        p = UserPreferences(user_id=user.id, language="en", captions_enabled=True, reduced_motion=False, voice="jade")
        db.add(p)
        db.flush()
    return p


def prefs_out(p: UserPreferences) -> dict:
    return {"language": p.language, "captions_enabled": p.captions_enabled, "reduced_motion": p.reduced_motion,
            "voice": p.voice or "jade"}


@router.get("/me")
def get_me(user: User = Depends(current_user)):
    return profile(user)


@router.patch("/me")
def patch_me(body: ProfileIn, user: User = Depends(require_csrf), db: Session = Depends(get_db)):
    u = db.get(User, user.id)
    u.display_name = body.display_name.strip()
    db.commit()
    return profile(u)


@router.get("/me/preferences")
def get_prefs(user: User = Depends(current_user), db: Session = Depends(get_db)):
    out = prefs_out(prefs(db, user))
    db.commit()
    return out


@router.patch("/me/preferences")
def patch_prefs(body: PrefsIn, user: User = Depends(require_csrf), db: Session = Depends(get_db)):
    p = prefs(db, user)
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(p, k, v)
    db.commit()
    return prefs_out(p)
