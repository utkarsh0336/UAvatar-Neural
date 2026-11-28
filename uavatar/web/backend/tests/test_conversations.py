"""Saved conversations: explicit save, repeat save (version), idempotency, rename (If-Match), owner-only, permanent
delete with no resurrection by a stale session, bounded resume. Real PostgreSQL; workers are stand-ins."""
from tests.test_auth import csrf, env  # noqa: F401
from tests.test_sessions import fake_pool, user  # noqa: F401


def start(c, turns):
    from app.api.v1 import sessions
    sid = c.post("/api/v1/sessions", json={"mode": "voice"}, headers=csrf(c)).json()["id"]
    sessions.LIVE[sid].turns = [{"id": f"t{i}", "role": r, "content": t, "language": "en"} for i, (r, t) in enumerate(turns)]
    return sid


def test_save_repeat_rename_delete_resume(env, fake_pool):
    fake_pool["left"] = 5
    a, b = user(env, "a@example.com"), user(env, "b@example.com")
    sid = start(a, [("user", "What is fever?"), ("assistant", "A raised body temperature.")])
    H = {**csrf(a), "Idempotency-Key": "s1"}
    r = a.post("/api/v1/conversations", json={"avatar_session_id": sid}, headers=H)
    assert r.status_code == 201 and r.json()["version"] == 1
    cid = r.json()["id"]
    assert a.post("/api/v1/conversations", json={"avatar_session_id": sid}, headers=H).json()["id"] == cid   # idempotent
    assert a.get("/api/v1/conversations").json()["items"][0]["title"] == "What is fever?"
    # B cannot see, save into, rename, resume or delete A's conversation; B cannot save A's session
    for call in (lambda: b.get(f"/api/v1/conversations/{cid}"),
                 lambda: b.patch(f"/api/v1/conversations/{cid}", json={"title": "x"}, headers={**csrf(b), "If-Match": "1"}),
                 lambda: b.delete(f"/api/v1/conversations/{cid}", headers=csrf(b)),
                 lambda: b.post(f"/api/v1/conversations/{cid}/resume", json={"mode": "voice"}, headers=csrf(b)),
                 lambda: b.post("/api/v1/conversations", json={"avatar_session_id": sid}, headers=csrf(b))):
        assert call().status_code == 404
    assert b.get("/api/v1/conversations").json()["items"] == []
    # repeat Save after more turns
    from app.api.v1 import sessions
    sessions.LIVE[sid].turns.append({"id": "t2", "role": "user", "content": "Thanks", "language": "en"})
    assert a.post(f"/api/v1/conversations/{cid}/save", json={"avatar_session_id": sid, "expected_version": 1}, headers=csrf(a)).json()["version"] == 2
    assert a.post(f"/api/v1/conversations/{cid}/save", json={"avatar_session_id": sid, "expected_version": 1}, headers=csrf(a)).json()["code"] == "CONVERSATION_VERSION_CONFLICT"
    assert len(a.get(f"/api/v1/conversations/{cid}").json()["messages"]) == 3
    # rename needs the current version
    assert a.patch(f"/api/v1/conversations/{cid}", json={"title": "Fever"}, headers=csrf(a)).status_code == 428
    assert a.patch(f"/api/v1/conversations/{cid}", json={"title": "Fever"}, headers={**csrf(a), "If-Match": "1"}).status_code == 409
    assert a.patch(f"/api/v1/conversations/{cid}", json={"title": "Fever"}, headers={**csrf(a), "If-Match": "2"}).json()["version"] == 3
    a.post(f"/api/v1/sessions/{sid}/end", headers=csrf(a))
    # resume: bounded prior turns, new session linked to the conversation
    r = a.post(f"/api/v1/conversations/{cid}/resume", json={"mode": "voice"}, headers=csrf(a))
    assert r.status_code == 201 and r.json()["restored_turns"] == 3
    rsid = r.json()["id"]
    assert sessions.LIVE[rsid].conversation_id == cid
    # delete while resumed: permanent, and the stale session can never re-save it
    assert a.delete(f"/api/v1/conversations/{cid}", headers=csrf(a)).status_code == 204
    assert a.get(f"/api/v1/conversations/{cid}").status_code == 404
    assert a.post(f"/api/v1/conversations/{cid}/save", json={"avatar_session_id": rsid, "expected_version": 3}, headers=csrf(a)).status_code == 404
    assert sessions.LIVE[rsid].turns == []                      # restored (deleted) turns dropped from the live session
    from sqlalchemy import create_engine, text
    import os
    with create_engine(os.environ["UAVATAR_TEST_DATABASE_URL"]).connect() as cn:
        assert cn.execute(text("select count(*) from messages")).scalar() == 0
        assert cn.execute(text("select count(*) from conversation_resumes")).scalar() == 0


def test_nothing_to_save_and_pagination(env, fake_pool):
    fake_pool["left"] = 5
    a = user(env, "a@example.com")
    sid = start(a, [])
    assert a.post("/api/v1/conversations", json={"avatar_session_id": sid}, headers=csrf(a)).json()["code"] == "SESSION_STATE_CONFLICT"
    from app.api.v1 import sessions
    for i in range(3):
        sessions.LIVE[sid].turns = [{"id": f"x{i}", "role": "user", "content": f"q{i}", "language": "en"}]
        sessions.LIVE[sid].conversation_id = None
        a.post("/api/v1/conversations", json={"avatar_session_id": sid, "title": f"c{i}"}, headers=csrf(a))
    p1 = a.get("/api/v1/conversations?limit=2").json()
    p2 = a.get(f"/api/v1/conversations?limit=2&cursor={p1['next_cursor']}").json()
    assert len(p1["items"]) == 2 and len(p2["items"]) == 1 and p2["next_cursor"] is None
    assert {i["title"] for i in p1["items"] + p2["items"]} == {"c0", "c1", "c2"}
