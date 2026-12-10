"""Reject a surface trace that does not hold genuine, fully observed application runs.

usage: check_trace.py TRACE.jsonl MIN_CASES
A case is genuine when the driver launched the application and observed it to the end: stdout has
an "exit=" line, stderr is empty, and the exit code is not a driver failure (94 output not
observable, 96 usage, 97 killed, 98 no window). Unless the application itself ended early
("application exited during step"), every scripted output must be in the case's files:
shot:NAME -> out/shot-NAME.bmp, clip:NAME -> out/clip-NAME.bmp with pixel data (more than the 54-byte header),
savedialog:I:NAME -> a saved file NAME (the dialog may change the extension of NAME).
Exit 0 when every case is genuine and there are at least MIN_CASES cases.
"""
import json
import posixpath
import sys

cases = {}
for line in open(sys.argv[1], encoding="utf8"):
    e = json.loads(line)
    c = cases.setdefault(e["case"], {})
    if e["kind"] == "call":
        argv = e["args"]["argv"]
        c["steps"] = argv[argv.index("--steps") + 1].split(";") if "--steps" in argv else []
    elif e["kind"] in ("stdout", "stderr"):
        c[e["kind"]] = "".join(e["ret"]["lines"])
    elif e["kind"] == "fs":
        c["files"] = {k.replace("\\", "/") for k in e["state"]}
        c["sizes"] = {k.replace("\\", "/"): v.get("size", 0) for k, v in e["state"].items()}
    elif e["kind"] == "exit":
        c["code"] = e["ret"]["code"]


def missing_outputs(c):
    early = "application exited during step" in c.get("stdout", "")
    files, miss = c.get("files", set()), []
    for step in c.get("steps", []):
        op, _, arg = step.strip().partition(":")
        if early and op != "savedialog":  # a save dialog is required even when the application ended early
            continue
        if op == "shot" and "out/shot-%s.bmp" % arg not in files:
            miss.append(step)
        elif op == "clip" and (c.get("sizes", {}).get("out/clip-%s.bmp" % arg, 0) <= 54):
            miss.append(step)  # absent, text fallback or header-only bitmap
        elif op == "savedialog":
            stem = posixpath.splitext(arg.partition(":")[2])[0]
            if not any(f == stem or f.startswith(stem + ".") for f in files):
                miss.append(step)
    return miss


bad = []
for name, c in cases.items():
    if "exit=" not in c.get("stdout", "") or c.get("stderr") or c.get("code") in (None, 94, 96, 97, 98):
        bad.append(name)
    elif missing_outputs(c):
        bad.append("%s (missing %s)" % (name, ", ".join(missing_outputs(c))))
if bad or len(cases) < int(sys.argv[2]):
    print("surface trace rejected: %d cases, bad: %s" % (len(cases), ", ".join(bad[:10])))
    sys.exit(1)
print("surface trace ok: %d cases" % len(cases))
