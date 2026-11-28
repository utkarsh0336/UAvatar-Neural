"""Meaning vectors for company passages and questions (RAG-005a/b/d) - rules: docs/Listening_Rules.md "Company
knowledge: meaning vectors for every passage" and "semantic search with a reranker". ONNX, CPU ONLY, pinned files.

Profiles: "e5-small" (intfloat/multilingual-e5-small, RAG-005a) and "bge-m3" (BAAI/bge-m3, RAG-005d, owner's choice).

    Embedder(model_dir, threads, profile).encode(texts, kind="passage"|"query") -> float32 (n, dim), rows of length 1
    available(model_dir, profile) -> (True, "") or (False, reason)"""
import hashlib
import json
import os
import threading

import numpy as np

PROFILES = {
    "e5-small": {"model": "intfloat/multilingual-e5-small", "revision": "614241f622f53c4eeff9890bdc4f31cfecc418b3",
                 "model_file": "onnx/model.onnx", "tokenizer_file": "onnx/tokenizer.json",
                 "files_sha256": {"onnx/model.onnx":
                                  "ca456c06b3a9505ddfd9131408916dd79290368331e7d76bb621f1cba6bc8665"},
                 "passage_prefix": "passage: ", "query_prefix": "query: ", "pooling": "mean", "max_tokens": 512,
                 "normalize": True, "dim": 384},
    "bge-m3": {"model": "BAAI/bge-m3", "revision": "5617a9f61b028005a4858fdac845db406aefb181",
               "model_file": "onnx/model.onnx", "tokenizer_file": "onnx/tokenizer.json",
               "files_sha256": {                            # verified against the publisher (2026-11-21)
                   "onnx/model.onnx": "f84251230831afb359ab26d9fd37d5936d4d9bb5d1d5410e66442f630f24435b",
                   "onnx/model.onnx_data": "1eebfb28493f67bba03ce0ef64bfdc7fc5a3bd9d7493f818bb1d78cd798416b4",
                   "onnx/Constant_7_attr__value": "cdf16f72c5d07b36484056e601ed9687f78477e5d85cee85a34f2406b7fb5906",
                   "onnx/tokenizer.json": "6710678b12670bc442b99edc952c4d996ae309a7020c1fa0096dd245c2faf790"},
               "passage_prefix": "", "query_prefix": "", "pooling": "cls", "max_tokens": 512, "normalize": True,
               "dim": 1024},
}


def _settings(p):
    keys = ("model", "revision", "files_sha256", "passage_prefix", "query_prefix", "pooling", "max_tokens", "normalize",
            "dim")
    return {k: PROFILES[p][k] for k in keys}


def settings(profile="e5-small"):
    return _settings(profile)


def settings_sha(profile="e5-small"):
    return hashlib.sha256(json.dumps(_settings(profile), sort_keys=True).encode()).hexdigest()


# (RAG-005a names - the e5-small profile)
MODEL_ID = PROFILES["e5-small"]["model"]
REVISION = PROFILES["e5-small"]["revision"]
MODEL_SHA256 = PROFILES["e5-small"]["files_sha256"]["onnx/model.onnx"]
DIM = PROFILES["e5-small"]["dim"]
MAX_TOKENS = 512
SETTINGS = {"model": MODEL_ID, "revision": REVISION, "model_sha256": MODEL_SHA256, "passage_prefix": "passage: ",
            "query_prefix": "query: ", "pooling": "mean", "max_tokens": MAX_TOKENS, "normalize": True, "dim": DIM}
SETTINGS_SHA = hashlib.sha256(json.dumps(SETTINGS, sort_keys=True).encode()).hexdigest()
_HASHED = {}                                   # (path, size, mtime) -> sha256 (hashing large files once per process)


def profile_settings(profile):
    """The settings recorded in an index for this profile (e5-small keeps its RAG-005a form)."""
    return SETTINGS if profile == "e5-small" else _settings(profile)


def profile_settings_sha(profile):
    return SETTINGS_SHA if profile == "e5-small" else settings_sha(profile)


class EmbedError(Exception):
    """The model cannot be used (missing / changed / failed): callers fall back to keyword search."""


def _sha(path):
    st = os.stat(path)
    key = (path, st.st_size, st.st_mtime)
    if key not in _HASHED:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for b in iter(lambda: f.read(1 << 20), b""):
                h.update(b)
        _HASHED[key] = h.hexdigest()
    return _HASHED[key]


def available(model_dir, profile="e5-small"):
    p = PROFILES.get(profile)
    if p is None:
        return False, "UNKNOWN_PROFILE"
    if not model_dir or not os.path.isfile(os.path.join(model_dir, p["model_file"])) or \
            not os.path.isfile(os.path.join(model_dir, p["tokenizer_file"])):
        return False, "MODEL_MISSING"
    if not p["files_sha256"]:
        return False, "MODEL_NOT_PINNED"
    for rel, want in p["files_sha256"].items():
        f = os.path.join(model_dir, rel)
        if not os.path.isfile(f) or _sha(f) != want:
            return False, "MODEL_CHANGED"
    return True, ""


class Embedder:
    def __init__(self, model_dir, threads=2, profile="e5-small"):
        ok, why = available(model_dir, profile)
        if not ok:
            raise EmbedError(why)
        import onnxruntime as ort
        from tokenizers import Tokenizer
        self.p = PROFILES[profile]
        self.profile = profile
        so = ort.SessionOptions()
        so.intra_op_num_threads = max(1, int(threads))
        so.inter_op_num_threads = 1
        so.log_severity_level = 3
        self.session = ort.InferenceSession(os.path.join(model_dir, self.p["model_file"]), sess_options=so,
                                            providers=["CPUExecutionProvider"])            # never the GPU
        self.inputs = {i.name for i in self.session.get_inputs()}
        self.outputs = [o.name for o in self.session.get_outputs()]
        self.tok = Tokenizer.from_file(os.path.join(model_dir, self.p["tokenizer_file"]))
        self.tok.enable_truncation(self.p["max_tokens"])
        self.tok.enable_padding()
        self.lock = threading.Lock()
        self.dim = self.p["dim"]

    def encode(self, texts, kind="passage", batch=16):
        prefix = self.p["passage_prefix"] if kind == "passage" else self.p["query_prefix"]
        out = np.zeros((len(texts), self.dim), dtype=np.float32)
        for i in range(0, len(texts), batch):
            enc = self.tok.encode_batch([prefix + (t or "") for t in texts[i:i + batch]])
            ids = np.array([e.ids for e in enc], dtype=np.int64)
            mask = np.array([e.attention_mask for e in enc], dtype=np.int64)
            feeds = {"input_ids": ids, "attention_mask": mask}
            if "token_type_ids" in self.inputs:
                feeds["token_type_ids"] = np.zeros_like(ids)
            with self.lock:
                res = self.session.run(None, feeds)
            first = res[self.outputs.index("sentence_embedding")] if "sentence_embedding" in self.outputs else res[0]
            if first.ndim == 2:                                  # the export already pooled (a sentence vector)
                v = first.astype(np.float32)
            elif self.p["pooling"] == "cls":
                v = first[:, 0, :].astype(np.float32)
            else:
                m = mask[:, :, None].astype(np.float32)
                v = (first * m).sum(axis=1) / np.maximum(m.sum(axis=1), 1e-9)
            v /= np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-12)
            out[i:i + len(enc)] = v.astype(np.float32)
        return out


def check_matrix(matrix, n_rows, dim=DIM):
    """-> problems with a stored passage matrix (empty = fine)."""
    bad = []
    if not isinstance(matrix, np.ndarray) or matrix.dtype != np.float32 or matrix.ndim != 2:
        return ["EMBEDDINGS_TYPE"]
    if matrix.shape != (n_rows, dim):
        bad.append("EMBEDDINGS_SHAPE")
    if not np.isfinite(matrix).all():
        bad.append("EMBEDDINGS_NOT_FINITE")
    elif matrix.size and np.abs(np.linalg.norm(matrix, axis=1) - 1.0).max() > 1e-3:
        bad.append("EMBEDDINGS_NOT_NORMALISED")
    return bad
