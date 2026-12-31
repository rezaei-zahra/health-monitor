"""Container healthcheck: is the process alive? Exit code 0 = healthy."""

import os
import sys
import urllib.error
import urllib.request

port = os.environ.get("PORT", "8000")


try:
    # The URL is a fixed loopback address, so the S310 scheme warning does not apply.
    with urllib.request.urlopen(  # noqa: S310
        f"http://127.0.0.1:{port}/healthz", timeout=2
    ) as response:
        sys.exit(0 if response.status == 200 else 1)
except (urllib.error.URLError, TimeoutError):
    sys.exit(1)
