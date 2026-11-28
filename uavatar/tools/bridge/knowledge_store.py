'''Company knowledge store (RAG-003b): one immutable SQLite generation per update, the schema of
docs_RAG/DB_Design_RAG.md v1 (keyword mode in Stage A), atomic switching through active.json, read-only readers.
Rules: docs/Listening_Rules.md "Company knowledge: the update command". Nothing here sends data anywhere.'''
import hashlib
import json
import os
import secrets
import shutil
import sqlite3
import time

SCHEMA_VERSION = 1
EXTRACTOR_VERSION = "stageC-3"   # stageC-3: revisions (RAG-008b); stageC-2: PDF tables (RAG-008a); stageC-1: originals read (RAG-006a); stageA-2   # stageA-2: registration rows only with a registration detail (RAG-003c)
CHUNKER_VERSION = "stageA-1"
NORMALIZER_VERSION = "stageA-1"
HEARTBEAT = "session.heartbeat"          # written by the bridge while a session is on (no content)
HEARTBEAT_FRESH = 90.0                   # seconds: a heartbeat this recent = a conversation is going on
LOCK = "update.lock"
LOCK_STALE = 2 * 3600.0                  # an update lock older than this was left by a crash

# the exact DDL of DB_Design_RAG.md section 6 (copied by tools from the design document - keep them identical)
SCHEMA = r"""PRAGMA foreign_keys = ON;
PRAGMA journal_mode = DELETE;
PRAGMA synchronous = FULL;
PRAGMA user_version = 1;

BEGIN;

CREATE TABLE index_metadata (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
    generation_id TEXT NOT NULL UNIQUE CHECK (length(generation_id) > 0),
    schema_version INTEGER NOT NULL CHECK (schema_version = 1),
    retrieval_mode TEXT NOT NULL CHECK (retrieval_mode IN ('keyword', 'hybrid')),
    created_at TEXT NOT NULL,
    extractor_version TEXT NOT NULL,
    chunker_version TEXT NOT NULL,
    normalizer_version TEXT NOT NULL,
    build_config_sha256 TEXT NOT NULL CHECK (
        length(build_config_sha256) = 64
        AND build_config_sha256 NOT GLOB '*[^0-9a-f]*'),
    embedding_model_id TEXT,
    embedding_revision TEXT,
    embedding_dimension INTEGER,
    embedding_dtype TEXT,
    embedding_file_sha256 TEXT,
    CHECK (
        (retrieval_mode = 'keyword'
         AND embedding_model_id IS NULL AND embedding_revision IS NULL
         AND embedding_dimension IS NULL AND embedding_dtype IS NULL
         AND embedding_file_sha256 IS NULL)
        OR
        (retrieval_mode = 'hybrid'
         AND embedding_model_id IS NOT NULL AND embedding_revision IS NOT NULL
         AND embedding_dimension IS NOT NULL AND embedding_dimension > 0
         AND embedding_dtype IS NOT NULL AND embedding_dtype = 'float32'
         AND embedding_file_sha256 IS NOT NULL
         AND length(embedding_file_sha256) = 64
         AND embedding_file_sha256 NOT GLOB '*[^0-9a-f]*')
    )
);

CREATE TABLE documents (
    document_id TEXT PRIMARY KEY NOT NULL,
    source_title TEXT NOT NULL CHECK (length(trim(source_title)) > 0),
    source_format TEXT NOT NULL CHECK (
        source_format IN ('md', 'txt', 'pdf', 'docx', 'xlsx', 'pptx')),
    source_sha256 TEXT NOT NULL UNIQUE CHECK (
        length(source_sha256) = 64
        AND source_sha256 NOT GLOB '*[^0-9a-f]*'),
    revision_label TEXT,
    effective_date TEXT,
    expiry_date TEXT,
    date_scope_note TEXT,
    extraction_status TEXT NOT NULL CHECK (
        extraction_status IN ('ok', 'partial', 'unreadable')),
    CHECK (effective_date IS NULL OR expiry_date IS NULL
           OR expiry_date >= effective_date)
);

CREATE TABLE document_files (
    file_id TEXT PRIMARY KEY NOT NULL,
    document_id TEXT NOT NULL REFERENCES documents(document_id) ON DELETE CASCADE,
    relative_path TEXT NOT NULL COLLATE NOCASE UNIQUE,
    file_role TEXT NOT NULL CHECK (
        file_role IN ('original', 'duplicate', 'extracted_text')),
    file_sha256 TEXT NOT NULL CHECK (
        length(file_sha256) = 64 AND file_sha256 NOT GLOB '*[^0-9a-f]*'),
    byte_size INTEGER NOT NULL CHECK (byte_size >= 0),
    modified_at TEXT,
    CHECK (length(relative_path) > 0)
);

CREATE TABLE source_locations (
    location_id TEXT PRIMARY KEY NOT NULL,
    document_id TEXT NOT NULL REFERENCES documents(document_id) ON DELETE CASCADE,
    locator_key TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('page', 'slide', 'sheet', 'section', 'document')),
    page_start INTEGER,
    page_end INTEGER,
    slide_number INTEGER,
    sheet_name TEXT,
    row_start INTEGER,
    row_end INTEGER,
    section_label TEXT,
    printed_page_label TEXT,
    CHECK (
        (kind = 'page' AND page_start IS NOT NULL AND page_start >= 1
         AND page_end IS NOT NULL AND page_end >= page_start
         AND slide_number IS NULL AND sheet_name IS NULL
         AND row_start IS NULL AND row_end IS NULL)
        OR
        (kind = 'slide' AND slide_number IS NOT NULL AND slide_number >= 1
         AND page_start IS NULL AND page_end IS NULL AND sheet_name IS NULL
         AND row_start IS NULL AND row_end IS NULL)
        OR
        (kind = 'sheet' AND sheet_name IS NOT NULL AND length(sheet_name) > 0
         AND row_start IS NOT NULL AND row_start >= 1
         AND row_end IS NOT NULL AND row_end >= row_start
         AND page_start IS NULL AND page_end IS NULL AND slide_number IS NULL)
        OR
        (kind = 'section' AND section_label IS NOT NULL
         AND length(section_label) > 0
         AND page_start IS NULL AND page_end IS NULL AND slide_number IS NULL
         AND sheet_name IS NULL AND row_start IS NULL AND row_end IS NULL)
        OR
        (kind = 'document'
         AND page_start IS NULL AND page_end IS NULL AND slide_number IS NULL
         AND sheet_name IS NULL AND row_start IS NULL AND row_end IS NULL)
    ),
    UNIQUE (document_id, locator_key)
);

CREATE TABLE chunks (
    chunk_rowid INTEGER PRIMARY KEY,
    chunk_id TEXT NOT NULL UNIQUE,
    context_sha256 TEXT NOT NULL UNIQUE CHECK (
        length(context_sha256) = 64 AND context_sha256 NOT GLOB '*[^0-9a-f]*'),
    heading TEXT NOT NULL DEFAULT '',
    body TEXT NOT NULL CHECK (length(trim(body)) > 0),
    search_terms TEXT NOT NULL DEFAULT '',
    language TEXT NOT NULL DEFAULT 'unknown' CHECK (
        language IN ('en', 'hi', 'hinglish', 'mixed', 'other', 'unknown')),
    embedding_token_count INTEGER CHECK (embedding_token_count >= 0)
);

CREATE TABLE chunk_sources (
    chunk_rowid INTEGER NOT NULL REFERENCES chunks(chunk_rowid) ON DELETE CASCADE,
    location_id TEXT NOT NULL REFERENCES source_locations(location_id) ON DELETE CASCADE,
    occurrence_order INTEGER NOT NULL CHECK (occurrence_order >= 0),
    extraction_method TEXT NOT NULL CHECK (
        extraction_method IN ('native', 'ocr', 'prepared_text')),
    quality TEXT NOT NULL CHECK (quality IN ('usable', 'uncertain', 'unreadable')),
    quality_flags_json TEXT NOT NULL DEFAULT '[]',
    PRIMARY KEY (chunk_rowid, location_id)
);

CREATE TABLE products (
    product_id TEXT PRIMARY KEY NOT NULL,
    identity_key TEXT NOT NULL UNIQUE,
    manufacturer TEXT NOT NULL DEFAULT 'SPM Medicare Pvt. Ltd.',
    product_code TEXT,
    code_lookup TEXT,
    product_name TEXT NOT NULL CHECK (length(trim(product_name)) > 0),
    brand_name TEXT,
    variant_label TEXT,
    market TEXT NOT NULL DEFAULT 'unknown' CHECK (
        market IN ('india', 'export', 'other', 'unknown')),
    country_code TEXT,
    identity_status TEXT NOT NULL CHECK (
        identity_status IN ('resolved', 'ambiguous')),
    CHECK ((product_code IS NULL AND code_lookup IS NULL)
        OR (product_code IS NOT NULL AND code_lookup IS NOT NULL
            AND length(product_code) > 0 AND length(code_lookup) > 0))
);

CREATE TABLE product_aliases (
    alias_id TEXT PRIMARY KEY NOT NULL,
    product_id TEXT NOT NULL REFERENCES products(product_id) ON DELETE CASCADE,
    alias_text TEXT NOT NULL CHECK (length(trim(alias_text)) > 0),
    lookup_text TEXT NOT NULL CHECK (length(lookup_text) > 0),
    language TEXT NOT NULL CHECK (language IN ('en', 'hi', 'hinglish', 'other')),
    origin TEXT NOT NULL CHECK (origin IN ('source', 'curated', 'public_verified')),
    public_search_allowed INTEGER NOT NULL DEFAULT 0 CHECK (public_search_allowed IN (0, 1)),
    public_basis TEXT CHECK (public_basis IN ('owner_designated', 'public_verified')),
    public_evidence_ref TEXT,
    UNIQUE (product_id, lookup_text, language),
    CHECK (
        (public_search_allowed = 0 AND public_basis IS NULL
         AND public_evidence_ref IS NULL)
        OR
        (public_search_allowed = 1 AND public_basis IS NOT NULL
         AND public_evidence_ref IS NOT NULL AND length(public_evidence_ref) > 0)
    )
);

CREATE TABLE chunk_products (
    chunk_rowid INTEGER NOT NULL REFERENCES chunks(chunk_rowid) ON DELETE CASCADE,
    product_id TEXT NOT NULL REFERENCES products(product_id) ON DELETE CASCADE,
    association TEXT NOT NULL CHECK (association IN ('specific', 'family_mention')),
    PRIMARY KEY (chunk_rowid, product_id)
);

CREATE TABLE product_facts (
    fact_id TEXT PRIMARY KEY NOT NULL,
    product_id TEXT NOT NULL,
    chunk_rowid INTEGER NOT NULL,
    location_id TEXT NOT NULL,
    field_key TEXT NOT NULL CHECK (length(field_key) > 0),
    field_label TEXT NOT NULL CHECK (length(field_label) > 0),
    value_text TEXT NOT NULL CHECK (length(trim(value_text)) > 0),
    unit_text TEXT,
    qualifier_text TEXT,
    effective_date TEXT,
    expiry_date TEXT,
    extraction_quality TEXT NOT NULL CHECK (extraction_quality IN ('usable', 'uncertain')),
    FOREIGN KEY (chunk_rowid, product_id)
        REFERENCES chunk_products(chunk_rowid, product_id) ON DELETE CASCADE,
    FOREIGN KEY (chunk_rowid, location_id)
        REFERENCES chunk_sources(chunk_rowid, location_id) ON DELETE CASCADE,
    CHECK (effective_date IS NULL OR expiry_date IS NULL
           OR expiry_date >= effective_date)
);

CREATE TABLE embedding_rows (
    chunk_rowid INTEGER PRIMARY KEY REFERENCES chunks(chunk_rowid) ON DELETE CASCADE,
    matrix_row INTEGER NOT NULL UNIQUE CHECK (matrix_row >= 0)
);

CREATE INDEX idx_document_files_document ON document_files(document_id);
CREATE INDEX idx_locations_document ON source_locations(document_id);
CREATE INDEX idx_chunk_sources_location ON chunk_sources(location_id);
CREATE INDEX idx_products_code_market ON products(code_lookup, market);
CREATE INDEX idx_aliases_lookup ON product_aliases(lookup_text);
CREATE INDEX idx_aliases_public ON product_aliases(public_search_allowed, lookup_text);
CREATE INDEX idx_chunk_products_product ON chunk_products(product_id, chunk_rowid);
CREATE INDEX idx_facts_product_field ON product_facts(product_id, field_key);
CREATE INDEX idx_facts_source ON product_facts(chunk_rowid, location_id);
CREATE INDEX idx_facts_identity ON product_facts(chunk_rowid, product_id);

CREATE VIRTUAL TABLE chunks_fts USING fts5(
    heading,
    body,
    search_terms,
    content = 'chunks',
    content_rowid = 'chunk_rowid',
    tokenize = 'unicode61 remove_diacritics 0 categories ''L* N* Co Mn Mc'''
);

CREATE TRIGGER chunks_fts_insert AFTER INSERT ON chunks BEGIN
    INSERT INTO chunks_fts(rowid, heading, body, search_terms)
    VALUES (new.chunk_rowid, new.heading, new.body, new.search_terms);
END;

CREATE TRIGGER chunks_fts_delete AFTER DELETE ON chunks BEGIN
    INSERT INTO chunks_fts(chunks_fts, rowid, heading, body, search_terms)
    VALUES ('delete', old.chunk_rowid, old.heading, old.body, old.search_terms);
END;

CREATE TRIGGER chunks_fts_update AFTER UPDATE OF heading, body, search_terms ON chunks BEGIN
    INSERT INTO chunks_fts(chunks_fts, rowid, heading, body, search_terms)
    VALUES ('delete', old.chunk_rowid, old.heading, old.body, old.search_terms);
    INSERT INTO chunks_fts(rowid, heading, body, search_terms)
    VALUES (new.chunk_rowid, new.heading, new.body, new.search_terms);
END;

COMMIT;
"""


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def new_id(prefix):
    return f"{prefix}-{secrets.token_hex(8)}"


# ---------------------------------------------------------------- generation directory / active pointer
def gen_dir(state_dir, generation_id):
    if not generation_id or any(c in generation_id for c in "/\\:.") or len(generation_id) > 64:
        raise ValueError("invalid generation id")
    return os.path.join(state_dir, "generations", generation_id)


def read_active(state_dir):
    """active.json -> {"generation_id", "previous_generation_id"} or None (no index yet)."""
    try:
        with open(os.path.join(state_dir, "active.json"), encoding="utf-8") as f:
            a = json.load(f)
        gen_dir(state_dir, a["generation_id"])                  # validated identifier, never a path
        return a
    except (OSError, ValueError, KeyError, TypeError):
        return None


def write_active(state_dir, generation_id, previous):
    """Atomic switch: write a temporary file next to active.json, then os.replace (same filesystem)."""
    tmp = os.path.join(state_dir, "active.json.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"generation_id": generation_id, "previous_generation_id": previous}, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, os.path.join(state_dir, "active.json"))


class Reader:
    """One pinned generation, opened read-only (mode=ro). close() when the job ends."""

    def __init__(self, state_dir, generation_id):
        self.generation_id = generation_id
        self.fallback = False
        path = os.path.join(gen_dir(state_dir, generation_id), "knowledge.sqlite")
        if not os.path.exists(path):
            raise FileNotFoundError("generation database missing")
        uri = "file:" + path.replace("\\", "/") + "?mode=ro"
        self.conn = sqlite3.connect(uri, uri=True, check_same_thread=False)
        self.conn.execute("PRAGMA foreign_keys = ON")
        v = self.conn.execute("PRAGMA user_version").fetchone()[0]
        if v != SCHEMA_VERSION:
            self.conn.close()
            raise ValueError("INDEX_INCOMPATIBLE")

    def close(self):
        self.conn.close()


_CHECKED = {}                    # (state dir, generation) -> passed its quick check (once per process)
_BAD = set()                     # generations that failed a check or a search: never used again in this process


def _key(state_dir, generation_id):
    return (os.path.abspath(state_dir), generation_id)


def mark_bad(state_dir, generation_id):
    """RAG-006c: a search on this generation failed - use the previous one from now on."""
    _BAD.add(_key(state_dir, generation_id))


def _usable(state_dir, generation_id):
    k = _key(state_dir, generation_id)
    if not generation_id or k in _BAD:
        return None
    try:
        r = Reader(state_dir, generation_id)
    except (OSError, ValueError, sqlite3.Error):
        _BAD.add(k)
        return None
    if k not in _CHECKED:
        try:
            _CHECKED[k] = r.conn.execute("PRAGMA quick_check").fetchone()[0] == "ok"
        except sqlite3.Error:
            _CHECKED[k] = False
    if not _CHECKED[k]:
        r.close()
        _BAD.add(k)
        return None
    return r


def open_active(state_dir):
    """The active generation, read-only - or, when it is damaged, the PREVIOUS one (reader.fallback = True) - or None
    when there is no usable index (RAG-006c)."""
    a = read_active(state_dir)
    if not a:
        return None
    r = _usable(state_dir, a["generation_id"])
    if r is not None:
        return r
    r = _usable(state_dir, a.get("previous_generation_id"))
    if r is not None:
        r.fallback = True
    return r


def status(state_dir):
    a = read_active(state_dir)
    if not a:
        return {"state": "unavailable", "generation_id": None, "counts": {}}
    try:
        r = Reader(state_dir, a["generation_id"])
    except (OSError, ValueError, sqlite3.Error):
        return {"state": "unavailable", "generation_id": a["generation_id"], "counts": {}}
    q = r.conn.execute
    counts = {t: q(f"SELECT count(*) FROM {t}").fetchone()[0] for t in ("documents", "chunks", "products", "product_facts")}
    r.close()
    return {"state": "empty" if counts["chunks"] == 0 else "ready", "generation_id": a["generation_id"], "counts": counts}


# ---------------------------------------------------------------- session heartbeat and the updater lock
def session_active(state_dir, now=None):
    p = os.path.join(state_dir, HEARTBEAT)
    try:
        return ((now or time.time()) - os.path.getmtime(p)) < HEARTBEAT_FRESH
    except OSError:
        return False


class UpdaterBusy(Exception):
    pass


def _process_alive(pid):
    """Is process `pid` running? (Windows: OpenProcess + exit code - NEVER os.kill, which terminates on Windows.)"""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        k = ctypes.windll.kernel32
        h = k.OpenProcess(0x1000, False, pid)            # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return ctypes.GetLastError() == 5            # access denied = it exists
        try:
            code = ctypes.c_ulong()
            return bool(k.GetExitCodeProcess(h, ctypes.byref(code))) and code.value == 259    # STILL_ACTIVE
        finally:
            k.CloseHandle(h)
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except OSError:
        return True


class UpdateLock:
    """One update at a time across processes (O_EXCL create). A lock whose process is gone, or older than LOCK_STALE,
    is a crash leftover and is cleared."""

    def __init__(self, state_dir):
        self.path = os.path.join(state_dir, LOCK)

    def __enter__(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        for _ in range(2):
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(fd, json.dumps({"pid": os.getpid(), "at": time.time()}).encode())
                os.close(fd)
                return self
            except FileExistsError:
                try:
                    try:
                        with open(self.path, encoding="utf-8") as f:
                            owner = json.load(f).get("pid")
                    except (OSError, ValueError, AttributeError):
                        owner = None
                    gone = owner is not None and not _process_alive(owner)
                    if gone or time.time() - os.path.getmtime(self.path) > LOCK_STALE:
                        os.remove(self.path)
                        continue
                except OSError:
                    pass
                raise UpdaterBusy()
        raise UpdaterBusy()

    def __exit__(self, *a):
        try:
            os.remove(self.path)
        except OSError:
            pass
        return False


# ---------------------------------------------------------------- building one generation
class Builder:
    """Writes ONE new generation database in a staging directory. Nothing touches the active generation."""

    def __init__(self, path, generation_id, build_config_sha256):
        self.path = path
        self.conn = sqlite3.connect(path)
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.executescript(SCHEMA)
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.execute(
            "INSERT INTO index_metadata (singleton, generation_id, schema_version, retrieval_mode, created_at, "
            "extractor_version, chunker_version, normalizer_version, build_config_sha256) "
            "VALUES (1, ?, ?, 'keyword', ?, ?, ?, ?, ?)",
            (generation_id, SCHEMA_VERSION, time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), EXTRACTOR_VERSION,
             CHUNKER_VERSION, NORMALIZER_VERSION, build_config_sha256))
        self._ctx = set()

    def x(self, sql, args=()):
        return self.conn.execute(sql, args)

    def document(self, title, fmt, sha, status="ok", revision=None, effective=None, expiry=None):
        did = new_id("doc")
        self.x("INSERT INTO documents (document_id, source_title, source_format, source_sha256, revision_label, "
               "effective_date, expiry_date, extraction_status) VALUES (?,?,?,?,?,?,?,?)",
               (did, title, fmt, sha, revision, effective, expiry, status))
        return did

    def file(self, document_id, rel, role, sha, size, modified=None):
        self.x("INSERT INTO document_files (file_id, document_id, relative_path, file_role, file_sha256, byte_size, "
               "modified_at) VALUES (?,?,?,?,?,?,?)", (new_id("file"), document_id, rel, role, sha, size, modified))

    def location(self, document_id, kind, **kw):
        key = kind + ":" + "|".join(f"{k}={kw.get(k)}" for k in sorted(kw))
        row = self.x("SELECT location_id FROM source_locations WHERE document_id=? AND locator_key=?",
                     (document_id, key)).fetchone()
        if row:
            return row[0]
        lid = new_id("loc")
        self.x("INSERT INTO source_locations (location_id, document_id, locator_key, kind, page_start, page_end, "
               "slide_number, sheet_name, row_start, row_end, section_label, printed_page_label) "
               "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
               (lid, document_id, key, kind, kw.get("page_start"), kw.get("page_end"), kw.get("slide_number"),
                kw.get("sheet_name"), kw.get("row_start"), kw.get("row_end"), kw.get("section_label"),
                kw.get("printed_page_label")))
        return lid

    def chunk(self, heading, body, search_terms="", language="unknown", context=""):
        """-> chunk_rowid; an identical passage in the same context is stored once (returns the existing row)."""
        ctx = hashlib.sha256((context + "\x1f" + heading + "\x1f" + body).encode("utf-8")).hexdigest()
        row = self.x("SELECT chunk_rowid FROM chunks WHERE context_sha256=?", (ctx,)).fetchone()
        if row:
            return row[0]
        cur = self.x("INSERT INTO chunks (chunk_id, context_sha256, heading, body, search_terms, language) "
                     "VALUES (?,?,?,?,?,?)", (new_id("chunk"), ctx, heading, body, search_terms, language))
        return cur.lastrowid

    def chunk_source(self, chunk_rowid, location_id, order, method, quality, flags=()):
        self.x("INSERT OR IGNORE INTO chunk_sources (chunk_rowid, location_id, occurrence_order, extraction_method, "
               "quality, quality_flags_json) VALUES (?,?,?,?,?,?)",
               (chunk_rowid, location_id, order, method, quality, json.dumps(list(flags))))

    def product(self, identity_key, name, code=None, code_lookup=None, brand=None, variant=None, market="unknown",
                country=None, status="resolved"):
        row = self.x("SELECT product_id FROM products WHERE identity_key=?", (identity_key,)).fetchone()
        if row:
            return row[0]
        pid = new_id("prod")
        self.x("INSERT INTO products (product_id, identity_key, product_code, code_lookup, product_name, brand_name, "
               "variant_label, market, country_code, identity_status) VALUES (?,?,?,?,?,?,?,?,?,?)",
               (pid, identity_key, code, code_lookup, name, brand, variant, market, country, status))
        return pid

    def alias(self, product_id, text, lookup, language, origin="source"):
        self.x("INSERT OR IGNORE INTO product_aliases (alias_id, product_id, alias_text, lookup_text, language, origin) "
               "VALUES (?,?,?,?,?,?)", (new_id("alias"), product_id, text, lookup, language, origin))

    def chunk_product(self, chunk_rowid, product_id, association="specific"):
        self.x("INSERT OR IGNORE INTO chunk_products (chunk_rowid, product_id, association) VALUES (?,?,?)",
               (chunk_rowid, product_id, association))

    def fact(self, product_id, chunk_rowid, location_id, key, label, value, unit=None, qualifier=None,
             effective=None, expiry=None, quality="usable"):
        self.x("INSERT INTO product_facts (fact_id, product_id, chunk_rowid, location_id, field_key, field_label, "
               "value_text, unit_text, qualifier_text, effective_date, expiry_date, extraction_quality) "
               "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
               (new_id("fact"), product_id, chunk_rowid, location_id, key, label, value, unit, qualifier, effective,
                expiry, quality))

    def counts(self):
        q = self.x
        return {"documents": q("SELECT count(*) FROM documents").fetchone()[0],
                "files": q("SELECT count(*) FROM document_files").fetchone()[0],
                "chunks": q("SELECT count(*) FROM chunks").fetchone()[0],
                "products": q("SELECT count(*) FROM products").fetchone()[0],
                "facts": q("SELECT count(*) FROM product_facts").fetchone()[0]}

    def passages_for_embedding(self):
        """[(chunk_rowid, heading, body)] in rowid order - the rows of embeddings.npy (RAG-005a)."""
        return self.x("SELECT chunk_rowid, heading, body FROM chunks ORDER BY chunk_rowid").fetchall()

    def set_embeddings(self, rowids, model_id, revision, dim, file_sha256):
        """RAG-005a: map passages to matrix rows and mark the generation hybrid - in ONE step (never half-hybrid)."""
        self.x("DELETE FROM embedding_rows")
        self.conn.executemany("INSERT INTO embedding_rows (chunk_rowid, matrix_row) VALUES (?, ?)",
                              [(r, i) for i, r in enumerate(rowids)])
        self.x("UPDATE index_metadata SET retrieval_mode='hybrid', embedding_model_id=?, embedding_revision=?, "
               "embedding_dimension=?, embedding_dtype='float32', embedding_file_sha256=?",
               (model_id, revision, dim, file_sha256))

    def validate(self, embeddings_path=None):
        """-> list of problems (empty = publishable). Run on the staging writer before closing it."""
        q = self.x
        bad = []
        if [r[0] for r in q("PRAGMA integrity_check").fetchall()] != ["ok"]:
            bad.append("INTEGRITY")
        if q("PRAGMA foreign_key_check").fetchall():
            bad.append("FOREIGN_KEYS")
        try:
            q("INSERT INTO chunks_fts(chunks_fts, rank) VALUES ('integrity-check', 1)")
        except sqlite3.DatabaseError:
            bad.append("FTS_INTEGRITY")
        if q("SELECT count(*) FROM index_metadata").fetchone()[0] != 1:
            bad.append("METADATA")
        if q("SELECT count(*) FROM chunks c WHERE NOT EXISTS (SELECT 1 FROM chunk_sources s WHERE "
             "s.chunk_rowid=c.chunk_rowid)").fetchone()[0]:
            bad.append("CHUNK_WITHOUT_SOURCE")
        if q("SELECT count(*) FROM documents d WHERE NOT EXISTS (SELECT 1 FROM document_files f WHERE "
             "f.document_id=d.document_id AND f.file_role IN ('original','duplicate','extracted_text'))").fetchone()[0]:
            bad.append("DOCUMENT_WITHOUT_FILE")
        if q("SELECT count(*) FROM products p WHERE NOT EXISTS (SELECT 1 FROM chunk_products c WHERE "
             "c.product_id=p.product_id)").fetchone()[0]:
            bad.append("PRODUCT_WITHOUT_PASSAGE")
        row = q("SELECT body FROM chunks LIMIT 1").fetchone()          # representative search works
        if row:
            import re
            w = re.findall(r"[\wऀ-ॿ]{4,}", row[0])
            if w and not q("SELECT count(*) FROM chunks_fts WHERE chunks_fts MATCH ?",
                           ('"' + w[0].replace('"', "") + '"',)).fetchone()[0]:
                bad.append("SEARCH")
        mode, dim, fsha = q("SELECT retrieval_mode, embedding_dimension, embedding_file_sha256 FROM index_metadata"
                            ).fetchone() or (None, None, None)
        n = q("SELECT count(*) FROM chunks").fetchone()[0]
        rows = [r for (r,) in q("SELECT matrix_row FROM embedding_rows ORDER BY matrix_row")]
        if mode == "hybrid":                     # RAG-005a: one row per passage, the file the metadata names
            if rows != list(range(n)):
                bad.append("EMBEDDING_ROWS")
            try:
                import numpy as np
                import knowledge_embed as ke
                if not embeddings_path or sha256_file(embeddings_path) != fsha:
                    bad.append("EMBEDDINGS_FILE")
                else:
                    m = np.load(embeddings_path, allow_pickle=False)
                    bad += ke.check_matrix(m, n, dim)
                    if m.ndim == 2 and m.shape[1] != dim:
                        bad.append("EMBEDDINGS_DIMENSION")
            except (OSError, ValueError, ImportError):
                bad.append("EMBEDDINGS_FILE")
        elif rows:
            bad.append("EMBEDDING_ROWS")
        return bad

    def close(self):
        self.conn.commit()
        self.conn.execute("PRAGMA journal_mode = DELETE")
        self.conn.close()


def remove_leftovers(state_dir):
    """RAG-006c: half-built folders of a stopped update (call only while holding the update lock). -> count removed."""
    base = os.path.join(state_dir, "generations")
    n = 0
    if os.path.isdir(base):
        for d in os.listdir(base):
            if d.endswith(".building"):
                shutil.rmtree(os.path.join(base, d), ignore_errors=True)
                n += not os.path.exists(os.path.join(base, d))
    return n


def cleanup(state_dir, keep):
    """Remove generation directories not in `keep` (and stale .building ones). Best effort: a directory still open by
    a reader on Windows is left and removed next time."""
    base = os.path.join(state_dir, "generations")
    if not os.path.isdir(base):
        return
    for d in os.listdir(base):
        if d not in keep:
            shutil.rmtree(os.path.join(base, d), ignore_errors=True)
