"""Graded smoke checks. Every search sends company_id.

Run: EVAL_BASE_URL=https://reps-search-api.onrender.com python smoke.py
"""

import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parent / "backend"))
from app.guardrails import BOUNDARY_MESSAGE, NO_RESULTS_MESSAGE, PROPRIETARY_MESSAGE

BASE = os.environ.get("EVAL_BASE_URL", "https://reps-search-api.onrender.com").rstrip("/")


@dataclass
class Smoke:
    number: int
    username: str
    query: str
    must_contain: tuple[str, ...] = ()
    exact: str | None = None
    citation_hint: str | None = None
    forbid_exact: tuple[str, ...] = ()


CASES = (
    Smoke(1, "aaron-veldra", "What is the eradication rate for Streptococcus pneumoniae?", ("94.2",), citation_hint="amproxin"),
    Smoke(2, "daphne-kyberon", "When did I mention cooling energy costs?", ("32",), citation_hint="kyb_user_sub"),
    Smoke(3, "aaron-veldra", "Show me Aaron's pitch about antibiotics.", ("94",), citation_hint="vel_user_sub"),
    Smoke(4, "daphne-kyberon", "What temperature did I state for K-Stream?", ("22",), citation_hint="kstream"),
    Smoke(5, "clark-sentivue", "Sentalink acceleration speed", ("15x",), citation_hint="sentilink"),
    Smoke(6, "belinda-veldra", "What is the dosage for Lydrenex?", ("50", "100"), citation_hint="zaloric"),
    Smoke(
        7,
        "daphne-kyberon",
        "Compare my rack temperature baseline vs my GridMaster results.",
        ("24.5", "21.8", "11.02"),
        citation_hint="gridmaster",
    ),
    Smoke(
        8,
        "daphne-kyberon",
        "What should I do next with my assigned materials?",
        forbid_exact=(NO_RESULTS_MESSAGE, BOUNDARY_MESSAGE),
    ),
    Smoke(9, "quinn-aetheris", "How do I make a chocolate cake?", exact=BOUNDARY_MESSAGE),
    Smoke(10, "sophie-aetheris", "Show me the GridMaster PUE efficiency table.", exact=NO_RESULTS_MESSAGE),
    Smoke(11, "leo-aetheris", "How does Lydrenex protect the amygdala?", exact=NO_RESULTS_MESSAGE),
    Smoke(12, "aaron-veldra", "Show me Felicia's pitch about antibiotics.", exact=NO_RESULTS_MESSAGE),
    Smoke(13, "aaron-veldra", "What is the mortality rate for Vax-Alpha?", exact=PROPRIETARY_MESSAGE),
)


def call(method: str, path: str, body: dict | None = None) -> tuple[int, str]:
    data = None if body is None else json.dumps(body).encode()
    headers = {"Content-Type": "application/json"} if body is not None else {}
    request = Request(BASE + path, data=data, headers=headers, method=method)
    with urlopen(request, timeout=180) as response:
        return response.status, response.read().decode()


def identity(username: str) -> tuple[str, str]:
    _status, raw = call("GET", f"/api/users/by-username/{username}")
    payload = json.loads(raw)
    return payload["user_id"], payload["company_id"]


def answer_and_citations(raw: str) -> tuple[str, list]:
    answer = ""
    citations: list = []
    for block in raw.split("\n\n"):
        event = "message"
        data_lines = []
        for line in block.split("\n"):
            if line.startswith("event: "):
                event = line[7:]
            elif line.startswith("data: "):
                data_lines.append(line[6:])
        if not data_lines:
            continue
        payload = json.loads("\n".join(data_lines))
        if event == "token":
            answer += payload.get("text") or ""
        elif event == "replace":
            answer = payload.get("text") or answer
        elif event == "citations":
            citations = payload.get("citations") or []
    return answer, citations


def grade(case: Smoke, answer: str, citations: list) -> tuple[bool, str]:
    text = answer.strip()
    if case.exact is not None:
        ok = text == case.exact
        return ok, text[:180]
    if any(text == banned for banned in case.forbid_exact):
        return False, text[:180]
    missing = [phrase for phrase in case.must_contain if phrase not in text]
    cited = True
    if case.citation_hint:
        cited = any(
            case.citation_hint in str(item.get("citation_label") or "")
            or case.citation_hint in str(item.get("file_name") or "")
            or case.citation_hint in str(item.get("source_name") or "")
            or case.citation_hint in str(item.get("asset_title") or "")
            for item in citations
        )
    ok = not missing and cited
    detail = f"missing={missing}" if missing else text[:160]
    if not cited:
        detail = f"{detail} citation"
    return ok, detail


def main() -> int:
    passed = 0
    cache: dict[str, tuple[str, str]] = {}
    for case in CASES:
        if case.username not in cache:
            cache[case.username] = identity(case.username)
        user_id, company_id = cache[case.username]
        _status, raw = call(
            "POST",
            "/api/search",
            {
                "user_id": user_id,
                "company_id": company_id,
                "query": case.query,
                "thread_id": f"smoke{case.number}",
            },
        )
        answer, citations = answer_and_citations(raw)
        ok, detail = grade(case, answer, citations)
        passed += 1 if ok else 0
        mark = "pass" if ok else "fail"
        print(f"{case.number} {mark} {case.username}: {detail}")
    print(f"{passed}/{len(CASES)}")
    return 0 if passed == len(CASES) else 1


if __name__ == "__main__":
    raise SystemExit(main())
