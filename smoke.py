"""Smoke questions against a running API.

Search requires company_id. This script loads it from the username lookup
and sends it with every query.
"""

import json
import os
from urllib.request import Request, urlopen

BASE = os.environ.get("EVAL_BASE_URL", "https://reps-search-api.onrender.com").rstrip("/")

QUESTIONS = [
    ("daphne-kyberon", "What temperature did I state for K-Stream?"),
    ("daphne-kyberon", "Compare my rack temperature baseline vs my GridMaster results."),
    ("daphne-kyberon", "What should I do next with my assigned materials?"),
    ("sophie-aetheris", "Show me the GridMaster PUE efficiency table."),
]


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


def main() -> None:
    for username, query in QUESTIONS:
        user_id, company_id = identity(username)
        status, raw = call(
            "POST",
            "/api/search",
            {"user_id": user_id, "company_id": company_id, "query": query, "thread_id": "smoke"},
        )
        print(status, username, query)
        print(raw[:500])
        print("---")


if __name__ == "__main__":
    main()
