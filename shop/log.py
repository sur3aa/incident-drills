"""One JSON object per line, so the logs can be searched by field."""
import json
import sys
import time


def log(event, **fields):
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    print(json.dumps({"time": now, "event": event, **fields}, default=str), file=sys.stdout, flush=True)
