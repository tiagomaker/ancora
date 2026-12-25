from ancora.services.retrieval import build_tsquery
from ancora.services.security import generate_key, hash_key, sign_payload


def test_tsquery_ors_words_and_keeps_codes():
    q = build_tsquery("Qual o preço do tênis TS-RUN-101?")
    assert "preço:*" in q
    assert "tênis:*" in q
    assert "(ts:* & run:* & 101:*)" in q
    assert " | " in q
    assert "o:*" not in q.split(" | ")  # short words dropped


def test_tsquery_empty():
    assert build_tsquery("a e o") == ""


def test_api_keys_are_hashed():
    key, prefix, digest = generate_key()
    assert key.startswith("anc_") and key.startswith(prefix)
    assert hash_key(key) == digest and digest != key


def test_webhook_signature_is_stable():
    assert sign_payload("s", b"{}", "1") == sign_payload("s", b"{}", "1")
    assert sign_payload("s", b"{}", "1") != sign_payload("s", b"{}", "2")


def test_min_relevance_keeps_keyword_only_hits_without_reranker():
    from ancora.services.retrieval import RetrievedChunk, apply_min_relevance

    def chunk(score, semantic_rank, keyword_rank):
        return RetrievedChunk(
            chunk_id="c",
            document_id="d",
            filename="f",
            content="x",
            page_start=None,
            page_end=None,
            score=score,
            rrf=0.0,
            semantic_rank=semantic_rank,
            keyword_rank=keyword_rank,
        )

    keyword_only = chunk(0.0, None, 1)
    weak_semantic = chunk(0.1, 5, None)
    strong = chunk(0.9, 1, 2)
    kept = apply_min_relevance([keyword_only, weak_semantic, strong], 0.5, reranked=False)
    assert kept == [keyword_only, strong]
    # With a reranker every chunk has a real score, so the filter applies to all.
    kept = apply_min_relevance([keyword_only, strong], 0.5, reranked=True)
    assert kept == [strong]
