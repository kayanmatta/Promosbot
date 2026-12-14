"""Imita o worker.mjs (mesmo protocolo) para testar o lado Python sem WhatsApp."""
import json
import os
import sys

for stream in (sys.stdin, sys.stdout, sys.stderr):
    stream.reconfigure(encoding="utf-8", errors="strict")

mode = os.environ.get("FAKE_MODE", "ok")
if mode == "not_paired":
    print(json.dumps({"event": "error", "error": "sessão não pareada"}), flush=True)
    sys.exit(2)
if mode == "noise":
    print("log qualquer que não é JSON", flush=True)
print(json.dumps({"event": "ready"}), flush=True)
for line in sys.stdin:
    req = json.loads(line)
    if req.get("cmd") == "exit":
        break
    if mode == "lost_confirmation":
        sys.exit(1)
    if mode == "silent":
        continue
    print(json.dumps({"id": req["id"], "ok": True, "echo": req.get("text", "")}, ensure_ascii=False), flush=True)
