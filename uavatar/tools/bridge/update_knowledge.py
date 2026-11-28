"""Update Nancy's company knowledge (RAG-003b) - the ONE command the owner runs after adding, replacing or removing
files in the knowledge folder:

    python tools/bridge/update_knowledge.py              build, check, then switch (only if something changed)
    python tools/bridge/update_knowledge.py --dry-run    show what would change; switch nothing
    python tools/bridge/update_knowledge.py --rebuild    build again even if nothing changed

Everything stays on this PC. The screen report shows COUNTS only; file-level details go to the local report
(validation.json in the new generation). Exit codes: 0 activated / unchanged / dry run, 2 invalid settings,
3 deferred (a conversation session is on) or another update running, 4 build or check failed (old index kept),
5 interrupted before switching. Rules: docs/Listening_Rules.md "Company knowledge: the update command"."""
import argparse
import hashlib
import json
import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import knowledge_embed as ke  # noqa: E402
import knowledge_ingest as ki  # noqa: E402
import knowledge_ocr as ko  # noqa: E402
import knowledge_store as ks  # noqa: E402

DEFAULT_SOURCE = r"C:\Users\USER\Desktop\UAvatar-Neural\knowledge_base"


def settings(config_path):
    try:
        with open(config_path, encoding="utf-8-sig") as f:
            k = (json.load(f).get("knowledge") or {})
    except (OSError, ValueError):
        k = {}
    source = k.get("source_dir") or DEFAULT_SOURCE
    state = k.get("state_dir") or ".rag"
    if not os.path.isabs(state):
        state = os.path.join(HERE, state)
    exclude = tuple(k.get("exclude") or ("README.md",))
    e = k.get("embedding") or {}
    profile = e.get("model") or "e5-small"                        # RAG-005d: "bge-m3" (owner's choice)
    model_dir = e.get("model_dir") or os.path.join("embed_models", {"e5-small": "multilingual-e5-small"}.get(profile,
                                                                                                          profile))
    if not os.path.isabs(model_dir):
        model_dir = os.path.join(HERE, model_dir)
    embed = {"enabled": e.get("enabled", True), "model_dir": model_dir, "profile": profile,
             "threads": int(e.get("build_threads") or 8)}
    o = dict(k.get("ocr") or {})
    if o.get("tessdata") and not os.path.isabs(o["tessdata"]):
        o["tessdata"] = os.path.join(HERE, o["tessdata"])
    embed["ocr"] = o
    return source, state, exclude, embed


def fingerprint(files, exclude, embedding="keyword"):
    blob = json.dumps({"files": sorted((f["rel"], f["sha"]) for f in files), "exclude": list(exclude),
                       "embedding": embedding,
                       "schema": ks.SCHEMA_VERSION, "extractor": ks.EXTRACTOR_VERSION,
                       "chunker": ks.CHUNKER_VERSION, "normalizer": ks.NORMALIZER_VERSION}, sort_keys=True)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def manifest_of(state, generation_id):
    try:
        with open(os.path.join(ks.gen_dir(state, generation_id), "manifest.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def embed_passages(b, path, embed, state, active):
    """RAG-005a: one meaning vector per passage -> embeddings.npy + embedding_rows. Vectors of passages whose text and
    model settings are unchanged are reused from the active generation. -> (encoded, reused)."""
    import hashlib as _h
    import numpy as np
    rows = b.passages_for_embedding()
    pf = embed.get("profile", "e5-small")
    ssha, dim = ke.profile_settings_sha(pf), ke.PROFILES[pf]["dim"]
    keys = [_h.sha256(f"{ssha}|{h}|{t}".encode()).hexdigest() for _, h, t in rows]
    old = _old_vectors(state, active, pf)
    matrix = np.zeros((len(rows), dim), dtype=np.float32)
    todo = []
    for i, k in enumerate(keys):
        if k in old:
            matrix[i] = old[k]
        else:
            todo.append(i)
    if os.environ.get("NANCY_KB_TEST_EMBED_FAIL"):                # tests: the model fails while encoding
        raise ke.EmbedError("test failure")
    if todo:
        emb = ke.Embedder(embed["model_dir"], threads=embed["threads"], profile=pf)
        vecs = emb.encode([(rows[i][1] + "\n" + rows[i][2]).strip() for i in todo], kind="passage")
        for j, i in enumerate(todo):
            matrix[i] = vecs[j]
    with open(path, "wb") as f:
        np.save(f, matrix, allow_pickle=False)
    b.set_embeddings([r for r, _, _ in rows], ke.PROFILES[pf]["model"], ke.PROFILES[pf]["revision"], dim,
                     ks.sha256_file(path))
    return len(todo), len(rows) - len(todo)


def _old_vectors(state, active, pf="e5-small"):
    """{passage key: vector} from the active generation when it was built with the same model settings."""
    import hashlib as _h
    import sqlite3
    import numpy as np
    if not active:
        return {}
    try:
        man = manifest_of(state, active["generation_id"])
        if (man.get("embedding") or {}) != ke.profile_settings(pf):
            return {}
        g = ks.gen_dir(state, active["generation_id"])
        m = np.load(os.path.join(g, "embeddings.npy"), allow_pickle=False)
        con = sqlite3.connect("file:" + os.path.join(g, "knowledge.sqlite").replace("\\", "/") + "?mode=ro", uri=True)
        try:
            out = {}
            for h, t, row in con.execute("SELECT c.heading, c.body, e.matrix_row FROM chunks c JOIN embedding_rows e "
                                         "ON e.chunk_rowid = c.chunk_rowid"):
                out[_h.sha256(f"{ke.profile_settings_sha(pf)}|{h}|{t}".encode()).hexdigest()] = m[row]
            return out
        finally:
            con.close()
    except (OSError, ValueError, sqlite3.Error, IndexError):
        return {}


def show_status(state):
    """RAG-006c: the active / previous index - ids, dates, mode, counts, warnings, check result. No content."""
    import sqlite3
    a = ks.read_active(state)
    if not a:
        say("status: no knowledge index yet - run update_knowledge.py")
        return 2
    usable = False
    for label, gid in (("active", a["generation_id"]), ("previous", a.get("previous_generation_id"))):
        if not gid:
            continue
        man = manifest_of(state, gid)
        try:
            con = sqlite3.connect("file:" + os.path.join(ks.gen_dir(state, gid), "knowledge.sqlite").replace("\\", "/")
                                  + "?mode=ro", uri=True)
            ok = con.execute("PRAGMA quick_check").fetchone()[0] == "ok"
            con.close()
        except (sqlite3.Error, ValueError):
            ok = False
        usable = usable or ok
        built = time.strftime("%Y-%m-%d %H:%M", time.localtime(man["built_at"])) if man.get("built_at") else "?"
        try:
            with open(os.path.join(ks.gen_dir(state, gid), "validation.json"), encoding="utf-8") as f:
                warn = json.load(f).get("warnings") or []
        except (OSError, ValueError):
            warn = []
        say(f"{label}: {gid} built {built}, meaning vectors {'yes' if man.get('retrieval_mode') == 'hybrid' else 'no'}, check {'passed' if ok else 'FAILED'}, "
            f"counts {json.dumps(man.get('counts', {}), sort_keys=True)}" + (f", warnings {', '.join(warn)}" if warn else ""))
    return 0 if usable else 2


def say(msg):
    print(msg, flush=True)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Update Nancy's company knowledge index.")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--rebuild", action="store_true")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--config", default=os.path.join(HERE, "bridge_config.json"))
    a = ap.parse_args(argv)
    source, state, exclude, embed = settings(a.config)
    if a.status:
        return show_status(state)
    if not os.path.isdir(source):
        say("INVALID_CONFIG: the knowledge folder does not exist (bridge_config.json -> knowledge -> source_dir)")
        return 2
    os.makedirs(os.path.join(state, "generations"), exist_ok=True)
    if ks.session_active(state):
        say("deferred: a conversation session is on - stop the session in Nancy, then run the update again. "
            "Nothing was changed.")
        return 3
    try:
        lock = ks.UpdateLock(state).__enter__()
    except ks.UpdaterBusy:
        say("busy: another knowledge update is running - try again when it has finished. Nothing was changed.")
        return 3
    left = ks.remove_leftovers(state)                  # RAG-006c: half-built folders of a stopped update
    if left:
        say(f"removed {left} half-built folder(s) left by a stopped update")
    staging = None
    try:
        t0 = time.time()
        files, skipped, originals = ki.scan(source, exclude)
        emb_ok, emb_why = ke.available(embed["model_dir"], embed["profile"]) if embed["enabled"] else (False, "OFF")
        ocr = ko.Ocr(embed["ocr"], os.path.join(state, "ocr")) if embed["ocr"].get("enabled", True) else None
        ocr_warning = None
        if ocr is not None and not ocr.available():
            ocr, ocr_warning = None, "OCR_UNAVAILABLE"     # scanned PDFs keep their prepared text (rules)
        ocr_key = ocr.settings_sha() if ocr is not None else "off"
        emb_mode = (ke.profile_settings_sha(embed["profile"]) if emb_ok else "keyword") + "|ocr:" + ocr_key
        fp = fingerprint(files + [i for v in originals.values() for i in v], exclude, emb_mode)
        active = ks.read_active(state)
        old = manifest_of(state, active["generation_id"]) if active else {}
        old_files = dict(old.get("files", []))
        new_files = {f["rel"]: f["sha"] for f in files}
        new_files.update({i["rel"]: i["sha"] for v in originals.values() for i in v})
        added = sum(1 for r in new_files if r not in old_files)
        removed = sum(1 for r in old_files if r not in new_files)
        changed = sum(1 for r, s in new_files.items() if r in old_files and old_files[r] != s)
        diff = f"added {added}, changed {changed}, removed {removed}, skipped {len(skipped)}"
        if active and old.get("fingerprint") == fp and not a.rebuild:
            say(f"unchanged: the knowledge index is up to date (generation {active['generation_id']}; {diff}).")
            return 0
        if a.dry_run:
            say(f"dry run: {diff}. Nothing was switched.")
            return 0
        gid = time.strftime("gen-%Y%m%d-%H%M%S-") + os.urandom(3).hex()
        staging = os.path.join(state, "generations", gid + ".building")
        os.makedirs(staging)
        b = ks.Builder(os.path.join(staging, "knowledge.sqlite"), gid, hashlib.sha256(fp.encode()).hexdigest())
        try:
            issues = ki.build(b, files, skipped, originals, ocr=ocr)
            if os.environ.get("NANCY_KB_TEST_INTERRUPT"):          # tests: an interruption before the switch
                raise KeyboardInterrupt
            if os.environ.get("NANCY_KB_TEST_CRASH"):              # tests: an unexpected error during the build
                raise RuntimeError("test crash")
            emb_path = os.path.join(staging, "embeddings.npy")
            emb_report, emb_warning = "", None
            if emb_ok:
                try:
                    made, reused = embed_passages(b, emb_path, embed, state, active)
                    emb_report = f"; meaning vectors {made + reused} ({reused} reused)"
                except Exception as e:  # noqa: BLE001 - no model, no failure: a keyword-only index (rules)
                    emb_warning = "EMBEDDING_UNAVAILABLE"
                    emb_report = f"; meaning vectors: none ({type(e).__name__})"
                    if os.path.exists(emb_path):
                        os.remove(emb_path)
                    b.x("DELETE FROM embedding_rows")
                    b.x("UPDATE index_metadata SET retrieval_mode='keyword', embedding_model_id=NULL, "
                        "embedding_revision=NULL, embedding_dimension=NULL, embedding_dtype=NULL, "
                        "embedding_file_sha256=NULL")
            elif embed["enabled"]:
                emb_warning, emb_report = "EMBEDDING_UNAVAILABLE", f"; meaning vectors: none ({emb_why})"
            problems = b.validate(emb_path if os.path.exists(emb_path) else None)
            mode = b.x("SELECT retrieval_mode FROM index_metadata").fetchone()[0]
            counts = b.counts()
        finally:
            b.close()
        if problems:
            say(f"BUILD_FAILED: the new index did not pass its checks ({', '.join(problems)}). "
                f"The previous index stays active.")
            return 4
        again, _, again_orig = ki.scan(source, exclude)             # the files must not change during the build
        if fingerprint(again + [i for v in again_orig.values() for i in v], exclude, emb_mode) != fp:
            say("BUILD_FAILED: the knowledge folder changed during the build - run the update again. "
                "The previous index stays active.")
            return 4
        db = os.path.join(staging, "knowledge.sqlite")
        warnings = (["EMPTY_KNOWLEDGE"] if counts["documents"] == 0 else []) + ([emb_warning] if emb_warning else []) \
            + ([ocr_warning] if ocr_warning else [])
        if emb_warning:                          # a keyword-only build: the next update with the model rebuilds
            fp = fingerprint(files + [i for v in originals.values() for i in v], exclude, "keyword|ocr:" + ocr_key)
        with open(os.path.join(staging, "manifest.json"), "w", encoding="utf-8") as f:
            json.dump({"generation_id": gid, "fingerprint": fp, "schema_version": ks.SCHEMA_VERSION,
                       "retrieval_mode": mode,
                       "embedding": ke.profile_settings(embed["profile"]) if mode == "hybrid" else None,
                       "files": sorted(new_files.items()), "counts": counts,
                       "database_sha256": ks.sha256_file(db), "built_at": time.time()}, f, indent=1)
        with open(os.path.join(staging, "validation.json"), "w", encoding="utf-8") as f:
            json.dump({"generation_id": gid, "counts": counts, "warnings": warnings, "issues": issues,
                       "skipped": skipped}, f, indent=1, ensure_ascii=False)
        final = ks.gen_dir(state, gid)
        os.replace(staging, final)
        staging = None
        ks.write_active(state, gid, active["generation_id"] if active else None)       # the one atomic switch
        ks.cleanup(state, {gid} | ({active["generation_id"]} if active else set()))
        reasons = {}
        for s in skipped:
            reasons[s["reason"]] = reasons.get(s["reason"], 0) + 1
        say(f"activated: generation {gid} in {time.time() - t0:.1f} s - {diff}.")
        say(f"  documents {counts['documents']}, files {counts['files']}, passages {counts['chunks']}, "
            f"products {counts['products']}, facts {counts['facts']}; issues {len(issues)}; skipped by reason "
            f"{json.dumps(reasons, sort_keys=True)}{emb_report}" +
            (f"; warning {', '.join(warnings)}" if warnings else ""))
        say(f"  local report: {os.path.join(final, 'validation.json')}")
        return 0
    except KeyboardInterrupt:
        say("interrupted before switching - the previous index stays active.")
        return 5
    except ki.IngestError as e:
        say(f"BUILD_FAILED: {e.args[0] if e.args else 'IMPORT'} - a file could not be read. The previous index stays "
            f"active; nothing was switched.")
        return 4
    except Exception as e:  # noqa: BLE001 - ANY unexpected error: a clean failure, never a half switch or a traceback
        say(f"BUILD_FAILED: unexpected {type(e).__name__} - the previous index stays active; nothing was switched.")
        return 4
    finally:
        if staging and os.path.isdir(staging):
            shutil.rmtree(staging, ignore_errors=True)
        lock.__exit__(None, None, None)


if __name__ == "__main__":
    sys.exit(main())
