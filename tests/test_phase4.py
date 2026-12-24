# tests/test_phase4.py
"""Verification suite for Phase 4 (RAG Knowledge Base & 3GPP/NiralOS Runbook Retrieval)."""

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from rag.rag_store import RAGStore, chunk_markdown_file, search_runbooks


def test_markdown_section_chunking():
    docs_dir = PROJECT_ROOT / "rag" / "docs"
    md_files = list(docs_dir.glob("*.md"))
    assert len(md_files) >= 3

    total_chunks = 0
    for f in md_files:
        chunks = chunk_markdown_file(f)
        assert len(chunks) > 0
        for c in chunks:
            assert c["source"] == f.name
            assert c["section"]
            assert len(c["content"]) >= 30
        total_chunks += len(chunks)
    assert total_chunks >= 10


def test_rag_store_retrieval_accuracy():
    store = RAGStore()
    assert store.backend in ("chromadb", "lexical_fallback")
    assert len(store._chunks) >= 10

    # 1. UPF GTP-U packet drop query -> should retrieve Runbook 1
    r1 = store.search_runbooks("UPF packet drop GTP-U", top_k=3)
    assert r1["status"] == "ok"
    assert r1["match_count"] >= 1
    top_text_1 = " ".join(m["content"] + m["section"] for m in r1["results"]).lower()
    assert "gtp-u" in top_text_1 or "n3_n4_n6_stats" in top_text_1

    # 2. PFCP Cause 54 -> should retrieve Cause 54 section
    r2 = store.search_runbooks("N4 Session Establishment Failed Cause 54 Request Rejected", top_k=3)
    assert r2["status"] == "ok"
    assert any("54" in m["section"] or "54" in m["content"] for m in r2["results"])

    # 3. AMF Alarm ID 37 -> should retrieve Runbook 3 / NGAP section
    r3 = store.search_runbooks("AMF critical alarm_id 37 gNodeB disconnect", top_k=3)
    assert r3["status"] == "ok"
    assert any("37" in m["content"] or "alarm" in m["section"].lower() for m in r3["results"])

    # 4. UPF C-Module Crash context.c:855 -> should retrieve Runbook 2
    r4 = store.search_runbooks("context.c:855 upf_time_threshold_cb binary corruption", top_k=3)
    assert r4["status"] == "ok"
    assert any("context.c" in m["content"] for m in r4["results"])


def test_rag_empty_query_handling():
    res = search_runbooks("")
    assert res["status"] == "error"
    assert res["results"] == []
