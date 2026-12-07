import argparse
import json

from . import open_log, parse_iso, summarize

parser = argparse.ArgumentParser(prog="logpro")
parser.add_argument("file")
parser.add_argument("--since", type=parse_iso)
parser.add_argument("--until", type=parse_iso)
args = parser.parse_args()
print(json.dumps(summarize(open_log(args.file), args.since, args.until), sort_keys=True))
