"""Make a new API key: python -m app.keytool NAME

It is a separate program, not a `flask` command, because `flask` builds the application and
the application refuses to start without keys: you could never make the first one.
"""

import sys
from typing import TextIO

from app.services.keys import NAME_PATTERN, generate_key, hash_key

USAGE = "usage: python -m app.keytool NAME (lower-case letters, digits, - or _, up to 32)"


def main(argv: list[str], out: TextIO) -> int:
    if len(argv) != 1 or not NAME_PATTERN.fullmatch(argv[0]):
        print(USAGE, file=out)
        return 2
    name = argv[0]
    key = generate_key()
    print(f"API key for {name!r}. It is shown only now, give it to the client:", file=out)
    print(f" {key}", file=out)
    print(
        "Add this entry to API_KEYS in the gateway environment (separate entries with commas):",
        file=out,
    )
    print(f" {name}:{hash_key(key)}", file=out)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:], sys.stdout))
