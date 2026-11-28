"""Reranker for company evidence (RAG-005d, owner 2026-11-21) - rules: docs/Listening_Rules.md "Company knowledge:
semantic search with a reranker". BAAI/bge-reranker-v2-m3 (Apache-2.0), ONNX export by onnx-community, CPU ONLY,
pinned files. Reads the question TOGETHER with each passage and scores how well the passage answers it (0..1).

    Reranker(model_dir, threads, variant="int8"|"fp32").score(question, passages) -> [float]"""
import os
import threading

import numpy as np

import knowledge_embed as ke

MODEL = "BAAI/bge-reranker-v2-m3 (onnx-community/bge-reranker-v2-m3-ONNX)"
REVISION = "6f5ff65298512715a1e669753bc754d2bc8f367b"
FILES = {"fp32": "onnx/model.onnx", "int8": "onnx/model_int8.onnx"}
TOKENIZER_FILE = "tokenizer.json"
FILES_SHA256 = {                      # verified against the publisher (2026-11-21)
    "onnx/model.onnx": "faae32b124a9d54afb7e89b5e9896e03c18a9552d56d1d6b273a709a83012486",
    "onnx/model.onnx_data": "f009aa6c6cf21986fd7e0021fa66b20ccce27abc6900a57c7109c8496811bcbe",
    "onnx/model_int8.onnx": "912fc1215c2dbff6499700534bd8d31253af01573861abbfc43afd1fab6cce5d",
    "tokenizer.json": "8bf8afbfd11306bd872018c53bfdf2e160a56f8edbcf49933324404791c148d3"}
MAX_TOKENS = 512


class RerankError(Exception):
    """The reranker cannot be used: callers fall back to keyword search."""


def available(model_dir, variant="int8"):
    if variant not in FILES:
        return False, "UNKNOWN_VARIANT"
    f = os.path.join(model_dir or "", FILES[variant])
    if not model_dir or not os.path.isfile(f) or not os.path.isfile(os.path.join(model_dir, TOKENIZER_FILE)):
        return False, "MODEL_MISSING"
    need = [rel for rel in FILES_SHA256 if rel == FILES[variant] or rel.startswith(FILES[variant]) or
            rel == TOKENIZER_FILE]
    if not need:
        return False, "MODEL_NOT_PINNED"
    for rel in need:
        p = os.path.join(model_dir, rel)
        if not os.path.isfile(p) or ke._sha(p) != FILES_SHA256[rel]:
            return False, "MODEL_CHANGED"
    return True, ""


class Reranker:
    def __init__(self, model_dir, threads=4, variant="int8", max_tokens=MAX_TOKENS):
        ok, why = available(model_dir, variant)
        if not ok:
            raise RerankError(why)
        import onnxruntime as ort
        from tokenizers import Tokenizer
        so = ort.SessionOptions()
        so.intra_op_num_threads = max(1, int(threads))
        so.inter_op_num_threads = 1
        so.log_severity_level = 3
        self.session = ort.InferenceSession(os.path.join(model_dir, FILES[variant]), sess_options=so,
                                            providers=["CPUExecutionProvider"])            # never the GPU
        self.inputs = {i.name for i in self.session.get_inputs()}
        self.tok = Tokenizer.from_file(os.path.join(model_dir, TOKENIZER_FILE))
        self.tok.enable_truncation(int(max_tokens))
        self.tok.enable_padding()
        self.lock = threading.Lock()
        self.variant = variant

    def score(self, question, passages, batch=8):
        """-> relevance 0..1 per passage (sigmoid of the model's score)."""
        out = []
        for i in range(0, len(passages), batch):
            enc = self.tok.encode_batch([(question, p or "") for p in passages[i:i + batch]])
            ids = np.array([e.ids for e in enc], dtype=np.int64)
            mask = np.array([e.attention_mask for e in enc], dtype=np.int64)
            feeds = {"input_ids": ids, "attention_mask": mask}
            if "token_type_ids" in self.inputs:
                feeds["token_type_ids"] = np.zeros_like(ids)
            with self.lock:
                logits = self.session.run(None, feeds)[0]
            logits = np.asarray(logits, dtype=np.float64).reshape(len(enc), -1)[:, 0]
            out += list(1.0 / (1.0 + np.exp(-logits)))
        return [float(x) for x in out]
