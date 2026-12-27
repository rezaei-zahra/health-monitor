import io

import pytest

from app import keytool
from app.services.keys import KeyRing, hash_key, parse_keys


def run(*argv):
    out = io.StringIO()
    code = keytool.main(list(argv), out)
    return code, out.getvalue()


def test_it_prints_a_key_and_the_entry_that_matches_it():
    code, text = run("alice")
    assert code == 0
    key = next(word for word in text.split() if word.startswith("hm_"))
    entry = next(word for word in text.split() if word.startswith("alice:"))
    # The entry must be accepted by the gateway and must recognise the key.
    (api_key,) = parse_keys(entry)
    assert KeyRing((api_key,)).authenticate(key) is not None
    assert entry == f"alice:{hash_key(key)}"


def test_the_key_itself_is_never_part_of_the_entry():
    _, text = run("alice")
    key = next(word for word in text.split() if word.startswith("hm_"))
    entry = next(word for word in text.split() if word.startswith("alice:"))
    assert key not in entry


def test_every_run_makes_a_new_key():
    assert run("alice")[1] != run("alice")[1]


@pytest.mark.parametrize(
    "argv",
    [[], ["a", "b"], ["Alice"], ["has space"], ["-x"], ["x" * 40]],
)
def test_a_wrong_name_is_refused_with_a_message(argv):
    code, text = run(*argv)
    assert code == 2
    assert "usage" in text.lower()
    assert "hm_" not in text
