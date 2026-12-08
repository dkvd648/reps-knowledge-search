"""Run the spec cases against the API and write a markdown table.

Usage: EVAL_BASE_URL=http://localhost:8000 python -m eval
"""

import json
import os
import sys
import time
from urllib.request import Request, urlopen

from eval.cases import CASES, Check
from eval.metrics import citation_hit, summarize

BASE = os.environ.get("EVAL_BASE_URL", "http://localhost:8000").rstrip("/")
OUTPUT = os.environ.get("EVAL_OUTPUT", "eval/results.md")
RERANK_DELAY = float(os.environ.get("EVAL_RERANK_DELAY_SECONDS", "2"))


def request(method: str, path: str, body: dict | None = None) -> tuple[int, str]:
    data = None if body is None else json.dumps(body).encode()
    headers = {"Content-Type": "application/json"} if body is not None else {}
    req = Request(BASE + path, data=data, headers=headers, method=method)
    with urlopen(req, timeout=180) as response:
        return response.status, response.read().decode()


def identity(username: str) -> tuple[str, str]:
    _status, raw = request("GET", f"/api/users/by-username/{username}")
    payload = json.loads(raw)
    return payload["user_id"], payload["company_id"]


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


def run_case(case: Check, uid: str, company_id: str, *, rerank: bool, thread: str) -> dict:
    started = time.perf_counter()
    _status, raw = request(
        "POST",
        "/api/search",
        {
            "user_id": uid,
            "company_id": company_id,
            "query": case.query,
            "rerank": rerank,
            "thread_id": thread,
        },
    )
    total_ms = (time.perf_counter() - started) * 1000
    events = parse_sse(raw)
    answer = "".join(item["text"] for name, item in events if name == "token")
    for name, item in events:
        if name == "replace":
            answer = item.get("text") or answer
    citations = []
    rerank_ms = None
    rerank_path = None
    for name, item in events:
        if name == "citations":
            citations = item.get("citations") or []
        if name == "trace" and item.get("step") == "rerank":
            detail = item.get("detail") or {}
            rerank_ms = detail.get("rerank_latency_ms")
            rerank_path = detail.get("rerank_path")
    error = next((item.get("message") for name, item in events if name == "error"), "")
    ok, detail = case.judge(answer, citations)
    if error and not ok:
        detail = f"{detail} error={error}"
    return {
        "ok": ok,
        "detail": detail,
        "hit": citation_hit(citations, case.asset_hint),
        "total_ms": total_ms,
        "rerank_ms": rerank_ms,
        "rerank_path": rerank_path,
    }


def failed_mode(exc: BaseException) -> dict:
    """One latency-table row for a mode that raised or never ran."""
    return {
        "ok": False,
        "detail": str(exc),
        "hit": None,
        "total_ms": None,
        "rerank_ms": None,
        "rerank_path": None,
    }


def run_modes(run, case: Check, uid: str, company_id: str, index: int, *, between=None) -> tuple[dict, dict]:
    """Run rerank on and rerank off. Each mode gets a row even when a call raises."""
    try:
        on = run(case, uid, company_id, rerank=True, thread=f"eon{index}")
    except Exception as exc:  # noqa: BLE001 — the off row must still occupy this case
        return failed_mode(exc), failed_mode(exc)
    if between is not None:
        between()
    try:
        off = run(case, uid, company_id, rerank=False, thread=f"eoff{index}")
    except Exception as exc:  # noqa: BLE001
        off = failed_mode(exc)
    return on, off


def _fmt(value) -> str:
    if value is None:
        return ""
    if isinstance(value, float):
        return f"{value:.1f}"
    return str(value)


def main() -> int:
    rows = ["| Case | User | Result | Detail |", "| --- | --- | --- | --- |"]
    failed = 0
    cache: dict[str, tuple[str, str]] = {}
    compared: dict[str, list[dict]] = {"on": [], "off": []}
    def pause() -> None:
        if RERANK_DELAY > 0:
            time.sleep(RERANK_DELAY)

    for index, case in enumerate(CASES):
        try:
            if case.username not in cache:
                cache[case.username] = identity(case.username)
            uid, company_id = cache[case.username]
        except Exception as exc:  # noqa: BLE001
            on = off = failed_mode(exc)
        else:
            on, off = run_modes(run_case, case, uid, company_id, index, between=pause)
        compared["on"].append(on)
        compared["off"].append(off)
        outcome = on if not on["ok"] else off if not off["ok"] else on
        if not outcome["ok"]:
            failed += 1
        rows.append(
            f"| {case.name} | {case.username} | {'PASS' if outcome['ok'] else 'FAIL'} | {outcome['detail'].replace('|', '/')} |"
        )
    rows.append("")
    rows.append("## Retrieval and latency")
    rows.append("")
    rows.append("| Mode | Case | Hit | Path | Rerank ms | Total ms |")
    rows.append("| --- | --- | --- | --- | --- | --- |")
    for mode, records in compared.items():
        for case, record in zip(CASES, records):
            rows.append(
                "| {mode} | {name} | {hit} | {path} | {rerank} | {total} |".format(
                    mode=mode,
                    name=case.name,
                    hit="" if record.get("hit") is None else ("yes" if record["hit"] else "no"),
                    path=record.get("rerank_path") or "",
                    rerank=_fmt(record.get("rerank_ms")),
                    total=_fmt(record.get("total_ms")),
                )
            )
    rows.append("")
    rows.append("| Mode | Hit rate | p50 total ms | p95 total ms | p50 rerank ms | p95 rerank ms |")
    rows.append("| --- | --- | --- | --- | --- | --- |")
    for mode, records in compared.items():
        summary = summarize(records)
        rate = summary["hit_rate"]
        rows.append(
            "| {mode} | {rate} | {p50} | {p95} | {r50} | {r95} |".format(
                mode=mode,
                rate="" if rate is None else f"{rate:.2f}",
                p50=_fmt(summary["p50_total_ms"]),
                p95=_fmt(summary["p95_total_ms"]),
                r50=_fmt(summary["p50_rerank_ms"]),
                r95=_fmt(summary["p95_rerank_ms"]),
            )
        )
    text = "\n".join(rows) + "\n"
    os.makedirs(os.path.dirname(OUTPUT) or ".", exist_ok=True)
    with open(OUTPUT, "w", encoding="utf-8") as handle:
        handle.write(text)
    sys.stdout.write(text)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
