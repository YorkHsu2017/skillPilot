import json
import sys

from . import summarize

with open(sys.argv[1], encoding="utf-8", errors="replace") as handle:
    print(json.dumps(summarize(handle), sort_keys=True))
