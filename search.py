"""CodeFix 전용 색인. 입력한 사례 단위와 Chroma의 문서 단위가 같다."""
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import sqlite3
from functools import lru_cache
from threading import Lock

from filelock import FileLock

os.environ.setdefault("ANONYMIZED_TELEMETRY", "False")
os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
os.environ.setdefault("HF_HUB_DOWNLOAD_TIMEOUT", "90")

MODEL = "jhgan/ko-sroberta-multitask"
REVISION = "8fca7c9c98c26599be0e14b9916b11a756a26f19"
ONNX_FILE = "onnx/model_qint8_avx512_vnni.onnx"
MAX_LENGTH = 512
DB = Path(__file__).resolve().parent / ".codefix"
VECTOR = "ChromaDB 의미 검색"
KEYWORD = "원문 키워드 검색"
TOP_K = 3


class Encoder:
    """문서와 질문에 공통으로 쓰는 CPU 인코더."""

    def __init__(self):
        import onnxruntime as ort
        from huggingface_hub import hf_hub_download
        from tokenizers import Tokenizer

        def download(filename):
            return hf_hub_download(MODEL, filename, revision=REVISION)

        self.tokenizer = Tokenizer.from_file(download("tokenizer.json"))
        self.tokenizer.enable_truncation(max_length=MAX_LENGTH)
        self.tokenizer.enable_padding(pad_id=self.tokenizer.token_to_id("[PAD]"))
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 2
        self.session = ort.InferenceSession(download(ONNX_FILE), sess_options=opts,
                                            providers=["CPUExecutionProvider"])

    def embed(self, texts):
        import numpy as np

        batch = self.tokenizer.encode_batch(texts)
        arrays = {
            "input_ids": np.array([t.ids for t in batch], dtype=np.int64),
            "attention_mask": np.array([t.attention_mask for t in batch], dtype=np.int64),
            "token_type_ids": np.array([t.type_ids for t in batch], dtype=np.int64),
        }
        inputs = {item.name: arrays[item.name] for item in self.session.get_inputs()}
        hidden = self.session.run(["last_hidden_state"], inputs)[0]
        mask = arrays["attention_mask"][:, :, None].astype(np.float32)
        return ((hidden * mask).sum(axis=1) / mask.sum(axis=1).clip(min=1)).tolist()


@lru_cache(maxsize=1)
def encoder():
    return Encoder()


def searchable(row):
    meta = row["metadata"]
    return f"{meta['조제목']}\n{row['page_content']}"


def signature(rows):
    # 본문뿐 아니라 출처, 행 번호, 임베딩 입력과 모델도 캐시의 일부다.
    values = [MODEL, REVISION, ONNX_FILE, MAX_LENGTH, "mask-mean/cosine",
              rows, [searchable(r) for r in rows]]
    return hashlib.sha256(json.dumps(values, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


class VectorIndex:
    mode = VECTOR

    def __init__(self, rows, db=DB):
        import chromadb

        self.model = encoder()
        key = signature(rows)
        db.mkdir(parents=True, exist_ok=True)
        wanted = {row["id"] for row in rows}
        if not rows or len(wanted) != len(rows):
            raise ValueError("사례 번호는 비어 있거나 중복될 수 없습니다.")
        # 내용별 컬렉션으로 분리하면 이전 대화나 동시 요청에 새 근거가 섞이지 않는다.
        with FileLock(str(db / "build.lock"), timeout=120):
            self.client = chromadb.PersistentClient(path=str(db))
            self.collection = self.client.get_or_create_collection(
                name="codefix-" + key[:40], embedding_function=None,
                metadata={"hnsw:space": "cosine", "signature": key},
            )
            existing = set(self.collection.get(include=[])["ids"])
            self.reused = existing == wanted and self.collection.metadata.get("signature") == key
            if not self.reused:
                for start in range(0, len(rows), 4):
                    batch = rows[start:start + 4]
                    vectors = self.model.embed([searchable(r) for r in batch])
                    self.collection.upsert(
                        ids=[r["id"] for r in batch], embeddings=vectors,
                        documents=[r["page_content"] for r in batch],
                        metadatas=[r["metadata"] for r in batch],
                    )
                if existing - wanted:
                    self.collection.delete(ids=sorted(existing - wanted))
            self.count = self.collection.count()
            if self.count != len(rows) or set(self.collection.get(include=[])["ids"]) != wanted:
                raise RuntimeError("원문과 색인의 사례 번호가 다릅니다.")

    def search(self, question, k=TOP_K):
        result = self.collection.query(
            query_embeddings=self.model.embed([question]), n_results=min(self.count, k),
            include=["documents", "metadatas", "distances"],
        )
        return [dict(id=i, page_content=t, metadata=m, distance=float(d))
                for i, t, m, d in zip(*(result[key][0] for key in
                                       ("ids", "documents", "metadatas", "distances")))]


def terms(text):
    for token in re.findall(r"[가-힣]+|[a-z0-9_]+", text.casefold()):
        if token in {"있는지", "있는", "없는", "어떤", "어떻게", "했나요", "무엇인가요", "있나요", "하는", "한다"}:
            continue
        if token.isascii():
            yield token
        else:
            for i in range(len(token) - 1):
                yield token[i:i + 2]


class KeywordIndex:
    """의미 검색에 실패한 경우에만 한국어 두 글자 단위와 영문 단어를 검색한다."""
    mode = KEYWORD

    def __init__(self, rows):
        self.rows = rows
        self.count = len(rows)
        self.lock = Lock()
        self.db = sqlite3.connect(":memory:", check_same_thread=False)
        self.db.execute("CREATE VIRTUAL TABLE notes USING fts5(title, body)")
        for row in rows:
            fields = [row["metadata"]["조제목"], row["page_content"]]
            self.db.execute("INSERT INTO notes VALUES (?, ?)", [" ".join(terms(s)) for s in fields])
        self.db.commit()

    def search(self, question, k=TOP_K):
        tokens = list(terms(question))
        query = " OR ".join(f'"{term}"' for term in dict.fromkeys(tokens))
        if not query:
            return []
        with self.lock:
            matches = self.db.execute(
                "SELECT rowid FROM notes WHERE notes MATCH ? ORDER BY bm25(notes, 3, 1), rowid",
                (query,),
            ).fetchall()
        # 인접한 검색어가 같은 순서로 나오는 경우를 우선한다. 중간에 조사 한 글자 허용.
        pairs = set(zip(tokens, tokens[1:]))

        def proximity(row):
            words = list(terms(searchable(row)))
            nearby = set(zip(words, words[1:])) | set(zip(words, words[2:]))
            return len(pairs & nearby)

        found = [dict(self.rows[idx - 1], distance=None) for (idx,) in matches]
        return sorted(found, key=proximity, reverse=True)[:k]


def fallback(rows, exc):
    logging.getLogger(__name__).warning("Vector index unavailable (%s)", type(exc).__name__)
    return KeywordIndex(rows)
