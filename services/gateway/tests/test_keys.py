import hashlib

import pytest

from app.models.api_key import ApiKey
from app.services.keys import KeyRing, bearer_token, generate_key, hash_key, parse_keys

DIGEST = "a" * 64


def test_a_generated_key_has_a_prefix_and_enough_randomness():
    key = generate_key()
    assert key.startswith("hm_")
    assert len(key) >= 40  # 32 random bytes, written in base64


def test_two_generated_keys_differ():
    assert generate_key() != generate_key()


def test_the_hash_is_the_sha256_of_the_key():
    assert hash_key("hm_secret") == hashlib.sha256(b"hm_secret").hexdigest()


# --- the list of keys in the environment ---------------------------------------------------
def test_a_list_of_keys_is_read():
    other = "b" * 64
    assert parse_keys(f"alice:{DIGEST}, ci-bot:{other} ,") == (
        ApiKey("alice", DIGEST),
        ApiKey("ci-bot", other),
    )


def test_the_digest_is_stored_in_lower_case():
    assert parse_keys("alice:" + "AB" * 32) == (ApiKey("alice", "ab" * 32),)


def test_an_empty_list_has_no_keys():
    assert parse_keys("") == ()
    assert parse_keys(" , ") == ()


@pytest.mark.parametrize(
    "text",
    [
        "alice",  # no digest
        f"alice:{'a' * 63}",  # too short
        f"alice:{'g' * 64}",  # not hex
        f":{DIGEST}",  # no name
        f"Alice Smith:{DIGEST}",  # characters we do not allow in a name
        f"alice:{DIGEST}:extra",
        "hm_" + "x" * 40,  # somebody pasted the key itself instead of its hash
    ],
)
def test_a_bad_entry_is_refused(text):
    with pytest.raises(ValueError, match="API_KEYS|entry"):
        parse_keys(text)


def test_the_error_never_repeats_the_secret_part():
    secret = "hm_SECRETSECRETSECRETSECRETSECRETSECRET"  # noqa: S105 - a made-up value
    with pytest.raises(ValueError) as caught:
        parse_keys(secret)
    assert secret not in str(caught.value)


def test_two_keys_with_the_same_name_are_refused():
    with pytest.raises(ValueError, match="alice"):
        parse_keys(f"alice:{DIGEST},alice:{'b' * 64}")


# --- checking a key -------------------------------------------------------------------------
def ring(*names_and_keys):
    return KeyRing(tuple(ApiKey(name, hash_key(key)) for name, key in names_and_keys))


def test_a_known_key_is_recognised_and_named():
    keys = ring(("alice", "hm_one"), ("ci-bot", "hm_two"))
    assert keys.authenticate("hm_two") == ApiKey("ci-bot", hash_key("hm_two"))


@pytest.mark.parametrize("wrong", ["hm_three", "", "HM_ONE", "hm_one ", "hm_on"])
def test_an_unknown_key_is_not_recognised(wrong):
    assert ring(("alice", "hm_one")).authenticate(wrong) is None


def test_a_missing_key_is_not_recognised():
    assert ring(("alice", "hm_one")).authenticate(None) is None


def test_a_ring_without_keys_recognises_nobody():
    assert KeyRing(()).authenticate("hm_one") is None


def test_every_key_is_compared_even_after_a_match(monkeypatch):
    # Stopping at the first match would make the answer faster for the first key of the list,
    # and the time can be measured from outside.
    import hmac

    calls = []
    real = hmac.compare_digest
    monkeypatch.setattr(hmac, "compare_digest", lambda a, b: calls.append(1) or real(a, b))
    ring(("a", "hm_1"), ("b", "hm_2"), ("c", "hm_3")).authenticate("hm_1")
    assert len(calls) == 3


# --- the Authorization header -------------------------------------------------------------
@pytest.mark.parametrize(
    ("header", "token"),
    [
        ("Bearer hm_abc", "hm_abc"),
        ("bearer hm_abc", "hm_abc"),
        ("BEARER hm_abc", "hm_abc"),
    ],
)
def test_the_token_is_taken_from_a_bearer_header(header, token):
    assert bearer_token(header) == token


@pytest.mark.parametrize(
    "header",
    [None, "", "Bearer", "Bearer ", "Basic abc", "hm_abc", "Bearer a b", "Bearer " + "x" * 300],
)
def test_anything_else_gives_no_token(header):
    assert bearer_token(header) is None
