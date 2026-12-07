"""Run the spec cases against the API and write a markdown table.

Usage: EVAL_BASE_URL=http://localhost:8000 python -m eval
"""

import json
import os
import sys
from dataclasses import dataclass
from urllib.request import Request, urlopen

from eval.cases import CASES, Check

BASE = os.environ.get("EVAL_BASE_URL", "http://localhost:8000").rstrip("/")
OUTPUT = os.environ.get("EVAL_OUTPUT", "eval/results.md")


def request(method: str, path: str, body: dict | None = None) -> tuple[int, str]:
    data = None if body is None else json.dumps(body).encode()
    headers = {"Content-Type": "application/json"} if body is not None else {}
    req = Request(BASE + path, data=data, headers=headers, method=method)
    with urlopen(req, timeout=180) as response:
        return response.status, response.read().decode()


def user_id(username: str) -> str:
    _status, raw = request("GET", f"/api/users/by-username/{username}")
    return json.loads(raw)["user_id"]


def parse_sse(raw: str) -> list[tuple[str, dict]]:
    events = []
    for block in raw.split("\n\n"):
        event = "message"
        data = []
        for line in block.split("\n"):
            if line.startswith("event: "):
                event = line[7:]
            elif line.startswith("data: "):
                data.append(line[6:])
        if data:
            events.append((event, json.loads("\n".join(data))))
    return events


def run_case(case: Check, uid: str) -> tuple[bool, str]:
    _status, raw = request("POST", "/api/search", {"user_id": uid, "query": case.query})
    events = parse_sse(raw)
    answer = "".join(item["text"] for name, item in events if name == "token")
    for name, item in events:
        if name == "replace":
            answer = item.get("text") or answer
    citations = []
    for name, item in events:
        if name == "citations":
            citations = item.get("citations") or []
    error = next((item.get("message") for name, item in events if name == "error"), "")
    ok, detail = case.judge(answer, citations)
    if error and not ok:
        detail = f"{detail} error={error}"
    return ok, detail


def main() -> int:
    # Imported lazily so `python -m eval` from the repo root finds this package only.
    rows = ["| Case | User | Result | Detail |", "| --- | --- | --- | --- |"]
    failed = 0
    cache: dict[str, str] = {}
    for case in CASES:
        try:
            if case.username not in cache:
                cache[case.username] = user_id(case.username)
            ok, detail = run_case(case, cache[case.username])
        except Exception as exc:  # noqa: BLE001
            ok, detail = False, str(exc)
        if not ok:
            failed += 1
        rows.append(f"| {case.name} | {case.username} | {'PASS' if ok else 'FAIL'} | {detail.replace('|', '/')} |")
    text = "\n".join(rows) + "\n"
    os.makedirs(os.path.dirname(OUTPUT) or ".", exist_ok=True)
    with open(OUTPUT, "w", encoding="utf-8") as handle:
        handle.write(text)
    sys.stdout.write(text)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
