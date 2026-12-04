"""Test double for the AI engine. Behaviour is selected with FAKE_MODE.

normal          send engine.ready, answer requests (echo), exit on system.shutdown / EOF
noise           like normal but writes a non-JSON line to stdout first
crash           exit with code 3 immediately
ignore-shutdown answer system.shutdown but keep running and ignore stdin EOF
silent          never send engine.ready
"""

import json
import os
import sys
import time

mode = os.environ.get("FAKE_MODE", "normal")
counter = os.environ.get("FAKE_COUNTER")
if counter:
    with open(counter, "a", encoding="utf-8") as f:
        f.write("start\n")

if mode == "crash":
    sys.exit(3)


def send(msg):
    sys.stdout.write(json.dumps(msg, ensure_ascii=False) + "\n")
    sys.stdout.flush()


if mode == "noise":
    sys.stdout.write("this is not json\n")
    sys.stdout.flush()

if mode != "silent":
    send({"jsonrpc": "2.0", "method": "engine.ready", "params": {"engineVersion": "fake", "schemaRevision": "0001"}})

for line in sys.stdin:
    msg = json.loads(line)
    method = msg.get("method")
    if method == "sleep":
        time.sleep(msg["params"]["seconds"])
    if method == "fail":
        send({"jsonrpc": "2.0", "id": msg["id"], "error": {"code": -32000, "message": "nope", "data": {"code": "NOT_FOUND"}}})
        continue
    if method == "notify":
        send({"jsonrpc": "2.0", "method": "job.updated", "params": msg.get("params")})
    if method == "die":
        sys.exit(4)
    send({"jsonrpc": "2.0", "id": msg["id"], "result": {"method": method, "params": msg.get("params")}})
    if method == "system.shutdown" and mode != "ignore-shutdown":
        sys.exit(0)

if mode == "ignore-shutdown":
    while True:
        time.sleep(1)
