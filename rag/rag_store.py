# rag/rag_store.py
"""
Component 5 — RAG Knowledge Base (ChromaDB + Section-Aware Markdown Chunking).

Indexes 3GPP cause codes, NiralOS service maps, and troubleshooting runbooks from rag/docs/
into a local persistent ChromaDB store and exposes `search_runbooks(query, top_k=4)`.

Includes a deterministic pure-Python TF-IDF/BM25 fallback if ChromaDB/ONNX native DLLs
are unavailable in a restricted environment.
"""

import hashlib
import math
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from config.loader import load_config

TOKEN_PATTERN = re.compile(r"[a-zA-Z0-9_./:-]+")


def _tokenize(text: str) -> List[str]:
    return [t.lower() for t in TOKEN_PATTERN.findall(text) if len(t) > 1]


def chunk_markdown_file(file_path: Path) -> List[Dict[str, Any]]:
    """
    Split a Markdown file by ## / ### headings so each 3GPP cause code or runbook
    remains a self-contained semantic chunk.
    """
    text = file_path.read_text(encoding="utf-8", errors="ignore")
    lines = text.splitlines()

    doc_title = file_path.stem.replace("_", " ").title()
    current_heading = doc_title
    buffer: List[str] = []
    chunks: List[Dict[str, Any]] = []

    def _flush():
        content = "\n".join(buffer).strip()
        if len(content) < 30:
            return
        chunk_id = hashlib.md5(f"{file_path.name}:{current_heading}:{len(chunks)}".encode("utf-8")).hexdigest()[:16]
        chunks.append({
            "id": f"{file_path.stem}_{chunk_id}",
            "source": file_path.name,
            "section": current_heading,
            "content": content,
        })

    for line in lines:
        if line.startswith("# ") and not chunks and not buffer:
            doc_title = line[2:].strip()
            current_heading = doc_title
            continue
        if line.startswith("## ") or line.startswith("### "):
            _flush()
            buffer = [line]
            current_heading = line.lstrip("#").strip()
        else:
            buffer.append(line)

    _flush()
    return chunks


class RAGStore:
    """Local vector knowledge base for 3GPP cause codes and NiralOS runbooks."""

    def __init__(
        self,
        docs_dir: Optional[str | Path] = None,
        persist_dir: Optional[str | Path] = None,
        collection_name: Optional[str] = None,
        prefer_chroma: bool = True,
    ):
        rag_cfg = load_config("config.yaml").get("rag", {})
        self.docs_dir = self._resolve_path(docs_dir or rag_cfg.get("docs_dir", "rag/docs"))
        self.persist_dir = self._resolve_path(persist_dir or rag_cfg.get("persist_dir", "rag/chroma_db"))
        self.collection_name = collection_name or rag_cfg.get("collection_name", "niralos_5g_runbooks")
        self.default_top_k = int(rag_cfg.get("top_k", 4))

        self.backend: str = "uninitialized"
        self._chroma_client = None
        self._collection = None
        self._chunks: List[Dict[str, Any]] = []
        self._init_error: Optional[str] = None

        if prefer_chroma:
            self._init_chroma()
        if self.backend != "chromadb":
            self.backend = "lexical_fallback"

        self.index_documents()

    def _resolve_path(self, p: str | Path) -> Path:
        path = Path(p)
        return path if path.is_absolute() else (PROJECT_ROOT / path)

    def _init_chroma(self) -> None:
        try:
            import chromadb

            self.persist_dir.mkdir(parents=True, exist_ok=True)
            self._chroma_client = chromadb.PersistentClient(path=str(self.persist_dir))
            self._collection = self._chroma_client.get_or_create_collection(name=self.collection_name)
            self.backend = "chromadb"
        except Exception as e:
            self._init_error = str(e)
            self.backend = "lexical_fallback"

    def _load_all_chunks(self) -> List[Dict[str, Any]]:
        if not self.docs_dir.exists():
            return []
        all_chunks: List[Dict[str, Any]] = []
        for md_file in sorted(self.docs_dir.glob("*.md")):
            all_chunks.extend(chunk_markdown_file(md_file))
        return all_chunks

    def index_documents(self, force_rebuild: bool = False) -> Dict[str, Any]:
        chunks = self._load_all_chunks()
        self._chunks = chunks

        if self.backend == "chromadb" and self._collection is not None:
            try:
                if force_rebuild and self._chroma_client is not None:
                    self._chroma_client.delete_collection(self.collection_name)
                    self._collection = self._chroma_client.get_or_create_collection(name=self.collection_name)

                if chunks:
                    self._collection.upsert(
                        ids=[c["id"] for c in chunks],
                        documents=[c["content"] for c in chunks],
                        metadatas=[{"source": c["source"], "section": c["section"]} for c in chunks],
                    )
            except Exception as e:
                # If Chroma embedding model download/DLL fails, degrade smoothly to lexical search
                self._init_error = str(e)
                self.backend = "lexical_fallback"

        return {
            "status": "ok",
            "backend": self.backend,
            "docs_dir": str(self.docs_dir),
            "indexed_chunks": len(chunks),
            "note": self._init_error if self.backend != "chromadb" else None,
        }

    def search_runbooks(self, query: str, top_k: Optional[int] = None) -> Dict[str, Any]:
        k = int(top_k) if top_k is not None else self.default_top_k
        if not query or not query.strip():
            return {"status": "error", "error": "Query cannot be empty", "results": []}

        if not self._chunks:
            self.index_documents()

        if self.backend == "chromadb" and self._collection is not None and len(self._chunks) > 0:
            try:
                res = self._collection.query(
                    query_texts=[query],
                    n_results=min(k, len(self._chunks)),
                )
                docs = (res.get("documents") or [[]])[0]
                metas = (res.get("metadatas") or [[]])[0]
                dists = (res.get("distances") or [[]])[0]

                matches = []
                for doc, meta, dist in zip(docs, metas, dists):
                    score = round(1.0 / (1.0 + float(dist)), 4)
                    matches.append({
                        "source": (meta or {}).get("source", "unknown"),
                        "section": (meta or {}).get("section", "unknown"),
                        "score": score,
                        "content": doc,
                    })

                return {
                    "status": "ok",
                    "backend": "chromadb",
                    "query": query,
                    "match_count": len(matches),
                    "results": matches,
                }
            except Exception as e:
                self._init_error = str(e)
                self.backend = "lexical_fallback"

        return self._lexical_search(query, k)

    def _lexical_search(self, query: str, top_k: int) -> Dict[str, Any]:
        """Pure-Python TF-IDF / BM25-style ranking fallback."""
        q_tokens = _tokenize(query)
        if not q_tokens or not self._chunks:
            return {"status": "ok", "backend": "lexical_fallback", "query": query, "match_count": 0, "results": []}

        doc_tokens_list = [_tokenize(c["section"] + " " + c["content"]) for c in self._chunks]
        n_docs = len(self._chunks)
        df: Counter = Counter()
        for toks in doc_tokens_list:
            for t in set(toks):
                df[t] += 1

        avg_dl = sum(len(t) for t in doc_tokens_list) / max(n_docs, 1)
        k1, b = 1.5, 0.75

        scored = []
        for chunk, toks in zip(self._chunks, doc_tokens_list):
            tf = Counter(toks)
            dl = len(toks)
            score = 0.0
            for qt in q_tokens:
                if qt not in tf:
                    continue
                idf = math.log((n_docs - df[qt] + 0.5) / (df[qt] + 0.5) + 1.0)
                num = tf[qt] * (k1 + 1.0)
                den = tf[qt] + k1 * (1.0 - b + b * (dl / max(avg_dl, 1.0)))
                score += idf * (num / den)

            if score > 0:
                scored.append((score, chunk))

        scored.sort(key=lambda x: x[0], reverse=True)
        matches = [
            {
                "source": c["source"],
                "section": c["section"],
                "score": round(s, 4),
                "content": c["content"],
            }
            for s, c in scored[:top_k]
        ]

        return {
            "status": "ok",
            "backend": "lexical_fallback",
            "query": query,
            "match_count": len(matches),
            "results": matches,
        }


_DEFAULT_STORE: Optional[RAGStore] = None


def search_runbooks(query: str, top_k: int = 4) -> Dict[str, Any]:
    """Module-level helper for the AI Brain and API to query 3GPP/NiralOS runbooks."""
    global _DEFAULT_STORE
    if _DEFAULT_STORE is None:
        _DEFAULT_STORE = RAGStore()
    return _DEFAULT_STORE.search_runbooks(query=query, top_k=top_k)


if __name__ == "__main__":
    import json

    store = RAGStore()
    print(json.dumps({
        "backend": store.backend,
        "indexed_chunks": len(store._chunks),
    }, indent=2))

    for q in ("UPF packet drop GTP-U", "Cause 54 PFCP Request Rejected", "AMF alarm_id 37 gNodeB", "context.c:855 binary corruption"):
        res = store.search_runbooks(q, top_k=2)
        print(f"\n=== QUERY: {q} (backend={res['backend']}) ===")
        for m in res["results"]:
            print(f"  [{m['score']}] {m['source']} -> {m['section']}")
            print(f"    {m['content'][:160].replace(chr(10), ' ')}...")
