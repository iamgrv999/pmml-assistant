"""Manual end-to-end check of routing, CMS tools, KB retrieval and answer generation.

Runs against a live local server (real Bedrock, Haiku and the PMML CMS), so it costs
model calls. Start the API first, for example from backend/:

    .venv\\Scripts\\python.exe -m uvicorn app.main:app --port 8010 > server.log 2>&1

then:

    .venv\\Scripts\\python.exe scripts/e2e_router_check.py --base-url http://127.0.0.1:8010 \\
        --log server.log

With --log, router/CMS/KB log lines written during each request are matched to it.
Each query uses a fresh session so earlier answers do not influence routing context.
"""

import argparse
import json
import re
import sys
import time
from pathlib import Path

import httpx

# (kind, expected routes, message)
CASES = [
    ("KB", {"knowledge_base"}, "What is PMML?"),
    ("KB", {"knowledge_base"}, "PMML kya hai?"),
    ("KB", {"knowledge_base"}, "पीएमएमएल का समय क्या है?"),
    ("KB", {"knowledge_base"}, "Museum ki entry fee kitni hai?"),
    ("CMS", {"events"}, "Show upcoming events"),
    ("CMS", {"events"}, "आगामी कार्यक्रम बताइए"),
    ("PAST", {"events"}, "What were the recent events?"),
    ("PAST", {"events"}, "Pichle events kaun se the?"),
    ("PAST", {"events"}, "पिछले कार्यक्रम बताइए"),
    ("PAST", {"events"}, "Did PMML host any talks in September?"),
    ("CMS", {"latest_books"}, "Latest books dikhao"),
    ("CMS", {"holdings_search", "catalogue"}, "Show me the latest material related to Charan Singh."),
    (
        "CMS",
        {"holdings_search", "catalogue", "publications"},
        "Do you have documents related to Jawaharlal Nehru's writings?",
    ),
    ("CMS", {"holdings_search", "catalogue"}, "Mujhe Charan Singh se related documents chahiye."),
    ("CMS", {"news"}, "Latest PMML news about the planetarium"),
    ("CMS", {"planetarium"}, "Planetarium shows ka time kya hai?"),
    ("CMS", {"occasional_papers", "holdings_search"}, "Occasional papers on Lal Bahadur Shastri"),
    (
        "DOC",
        {"fellowships"},
        "can you give me application form for Tagore National Fellowship For Cultural Research",
    ),
    ("DOC", {"fellowships"}, "TNFCR guidelines"),
    ("DOC", {"fellowships"}, "Tagore fellowship ka advertisement dikhao"),
    ("DOC", {"fellowships"}, "Fellowship result 2025"),
    ("DOC", {"fellowships"}, "Scholar in residence programme details pdf"),
    ("DOC", {"publications", "holdings_search"}, "Do you have the publication Bengal Famine of 1943?"),
    ("DOC", {"press_releases"}, "Kala Sanskriti Vikas Yojana press release"),
    (
        "CMS+KB",
        {"events"},
        "What upcoming events are there and what is the entry ticket price?",
    ),
    (
        "CMS+KB",
        {"events"},
        "haal hi me hone waale events ke baare me bataye aur mai unki ticket kaise book kar sakta hu?",
    ),
    (
        "CMS+KB",
        {"fellowships"},
        "Fellowship ke liye apply kaise karein aur latest fellowship documents dikhao",
    ),
    (
        "CMS+KB",
        {"catalogue", "holdings_search", "archives"},
        "Charan Singh papers dekhne ke liye archive reading room kaise access karein?",
    ),
    ("ACTION", {"booking"}, "I want to book museum tickets"),
    ("ACTION", {"support"}, "I want to file a complaint"),
]

ROUTER_RE = re.compile(r"router router_source=(\S+) route=(\S+).*?needs_kb=(\S+)")
FALLBACK_RE = re.compile(r"router router_source=fallback.*?fallback_reason=([^\"]+)")
TOOL_RE = re.compile(r"router selected_tool=(\S+)(?: outcome=(\S+) records=(\d+))?")
KB_RE = re.compile(r"bedrock context cms_context=(\S+) kb_enabled=(\S+) kb_results=(\d+)")


def language_for(message: str) -> str:
    return "hi" if re.search(r"[ऀ-ॿ]", message) else "en"


def read_new_log(path: Path | None, offset: int) -> tuple[str, int]:
    if path is None or not path.exists():
        return "", offset
    with path.open("rb") as handle:
        handle.seek(offset)
        data = handle.read()
    return data.decode("utf-8", errors="replace"), offset + len(data)


def summarize_log(text: str) -> dict:
    summary: dict = {}
    if match := ROUTER_RE.search(text):
        summary.update(source=match.group(1), route=match.group(2), needs_kb=match.group(3))
    if match := FALLBACK_RE.search(text):
        summary.update(source="fallback", route="knowledge_base", reason=match.group(1)[:120])
    if match := TOOL_RE.search(text):
        summary.update(tool=match.group(1), cms_outcome=match.group(2), cms_records=match.group(3))
    kb = KB_RE.findall(text)
    if kb:
        summary.update(kb_enabled=kb[-1][1], kb_results=kb[-1][2])
    return summary


def parse_sse(text: str) -> dict:
    answer, status, actions, error = [], None, [], None
    for block in text.split("\n\n"):
        lines = block.strip().splitlines()
        if len(lines) < 2 or not lines[0].startswith("event: "):
            continue
        name, data = lines[0][7:], json.loads(lines[1][6:])
        if name == "delta":
            answer.append(data.get("text", ""))
        elif name == "complete":
            status = data.get("answerStatus")
        elif name == "actions":
            actions = data.get("actions", [])
        elif name == "error":
            error = data.get("code")
    return {"answer": "".join(answer), "status": status or error, "actions": actions}


def run(base_url: str, log_path: Path | None, only: str | None) -> int:
    client = httpx.Client(base_url=base_url, timeout=120)
    offset = log_path.stat().st_size if log_path and log_path.exists() else 0
    rows = []
    for kind, expected, message in CASES:
        if only and only.lower() not in kind.lower():
            continue
        result = {"kind": kind, "message": message, "expected": sorted(expected)}
        for mode in ("chat", "stream"):
            session = client.post("/api/v1/sessions", json={}).json()["sessionId"]
            body = {"sessionId": session, "message": message, "language": language_for(message)}
            started = time.time()
            if mode == "chat":
                response = client.post("/api/v1/chat", json=body)
                data = response.json()
                outcome = {
                    "answer": data.get("answer", ""),
                    "status": data.get("answerStatus"),
                    "actions": data.get("actions") or [],
                }
            else:
                response = client.post("/api/v1/chat/stream", json=body)
                outcome = parse_sse(response.text)
            outcome["seconds"] = round(time.time() - started, 1)
            time.sleep(0.5)
            log_text, offset = read_new_log(log_path, offset)
            outcome.update(summarize_log(log_text))
            outcome["actions"] = [f"{a.get('type')}:{a.get('label')}" for a in outcome["actions"]]
            result[mode] = outcome
        route = result["chat"].get("route")
        result["route_ok"] = route in expected if route else None
        rows.append(result)
        chat, stream = result["chat"], result["stream"]
        print(
            f"\n[{kind}] {message}\n"
            f"  route={route} source={chat.get('source')} needs_kb={chat.get('needs_kb')} "
            f"expected={'|'.join(sorted(expected))} ok={result['route_ok']}"
            + (f" reason={chat.get('reason')}" if chat.get("reason") else "")
            + f"\n  cms={chat.get('tool')}/{chat.get('cms_outcome')}/{chat.get('cms_records')} "
            f"kb_enabled={chat.get('kb_enabled')} kb_results={chat.get('kb_results')}\n"
            f"  chat:   {chat['status']} {chat['seconds']}s actions={chat['actions']}\n"
            f"          {chat['answer'][:300]!r}\n"
            f"  stream: {stream['status']} {stream['seconds']}s route={stream.get('route')} "
            f"actions={stream['actions']}\n"
            f"          {stream['answer'][:300]!r}",
            flush=True,
        )
    failed = [row for row in rows if row["route_ok"] is False]
    print(f"\n{len(rows) - len(failed)}/{len(rows)} routed as expected")
    return 1 if failed else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--log", type=Path, default=None)
    parser.add_argument("--only", default=None, help="Run only one kind: KB, CMS, CMS+KB, ACTION")
    args = parser.parse_args()
    sys.exit(run(args.base_url, args.log, args.only))
