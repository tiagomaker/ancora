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
