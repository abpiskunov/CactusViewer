"""Reject a surface trace that does not hold genuine application runs.

usage: check_trace.py TRACE.jsonl MIN_CASES
A case is genuine when the driver launched the application and closed it: stdout has an
"exit=" line, stderr is empty, and the exit code is not a driver failure (96 usage, 97 killed,
98 no window). Exit 0 when every case is genuine and there are at least MIN_CASES cases.
"""
import json
import sys

cases = {}
for line in open(sys.argv[1], encoding="utf8"):
    e = json.loads(line)
    c = cases.setdefault(e["case"], {})
    if e["kind"] in ("stdout", "stderr"):
        c[e["kind"]] = "".join(e["ret"]["lines"])
    elif e["kind"] == "exit":
        c["code"] = e["ret"]["code"]
bad = []
for name, c in cases.items():
    if "exit=" not in c.get("stdout", "") or c.get("stderr") or c.get("code") in (None, 96, 97, 98):
        bad.append(name)
if bad or len(cases) < int(sys.argv[2]):
    print("surface trace rejected: %d cases, bad: %s" % (len(cases), ", ".join(bad[:10])))
    sys.exit(1)
print("surface trace ok: %d cases" % len(cases))
