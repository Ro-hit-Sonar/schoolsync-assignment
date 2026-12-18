"""Wait until the service answers /healthz, or give up. Usage: python scripts/wait_healthy.py URL [seconds]"""
import sys
import time
import urllib.request

url, timeout = sys.argv[1], float(sys.argv[2]) if len(sys.argv) > 2 else 15
deadline = time.monotonic() + timeout
while time.monotonic() < deadline:
    try:
        with urllib.request.urlopen(f"{url}/healthz", timeout=1) as r:
            if r.status == 200:
                sys.exit(0)
    except OSError:  # not listening yet, or not healthy yet
        pass
    time.sleep(0.2)
sys.exit(f"{url} did not become healthy within {timeout:.0f}s")
