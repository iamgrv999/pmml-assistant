"""Export every public PMML CMS listing to Markdown for the knowledge base.

Reads the public CMS API (the same one pmml.gov.in uses), page by page, saves the raw
JSON, and writes one Markdown file per section with a Bedrock metadata sidecar:

    python scripts/export_cms_markdown.py
    python scripts/export_cms_markdown.py --out ../pmml_kb_additions/09-cms-listings \
        --raw ../cms_export_raw

Standard library only, so it runs with any Python 3.10+. The site itself renders its
lists in the browser from this API, so the API is the complete source.
"""

import argparse
import html
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path
from typing import Any

API_BASE = "https://admin.pmml.gov.in/api"
SITE = "https://pmml.gov.in"
PER_PAGE = 100
MAX_PAGES = 200
SKIP_FIELDS = {"id", "uuid", "slug", "sort_order", "status", "created_at", "updated_at"}
LINK_FIELDS = {"file", "pdf_file", "pdf_url", "url", "detail_url", "registration_url",
               "booking_url", "video_url", "image", "cover_image", "thumbnail"}

CATALOGUE_SECTIONS = {
    "institutional-collections": "Institutional Collections",
    "individual-collections": "Individual Collections",
    "miscellaneous-collections": "Miscellaneous Collections",
    "recent-acquisitions": "Recent Acquisitions",
    "digital-archives": "Digital Archives",
    "oral-history-transcripts": "Oral History Transcripts",
}

# (file name, title, API path, collection key or None, website page)
LISTS = [
    *(
        (f"catalogue-{slug}", f"Catalogue of Holdings: {title}", f"/cms/catalogue/{slug}",
         "collections", f"/archives/catalogue-holdings/{slug}")
        for slug, title in CATALOGUE_SECTIONS.items()
    ),
    ("library-latest-books", "Library: Latest Books", "/cms/library/latest-books", None,
     "/library/latest-books"),
    ("library-rare-books", "Library: Rare Books", "/cms/library/rare-books", None,
     "/library/rare-books"),
    ("publications", "PMML Publications", "/cms/publications", "publications",
     "/research/publications"),
    ("occasional-papers", "Occasional Papers", "/cms/occasional-papers", "papers",
     "/ccs/occasional-papers"),
    ("pmml-in-news", "PMML In News", "/cms/news", "news", "/media/news"),
    ("news-from-pmml", "News from PMML (Press Releases)", "/cms/press-releases",
     "press_releases", "/media/press-release"),
    ("photo-video-albums", "Photo and Video Albums", "/cms/media/albums", "albums",
     "/media/photo-gallery"),
    ("events", "PMML Events", "/cms/events", None, "/events"),
]
# (file name, title, API path, website page)
PAGES = [
    ("fellowships", "Fellowships", "/cms/fellowship", "/ccs/fellowship"),
    ("research-projects", "Research Projects", "/cms/projects", "/research/projects"),
    ("archives", "Archives", "/cms/archives", "/archives"),
    ("seminars", "Seminars and Lectures", "/cms/seminars", "/ccs/seminars"),
    ("nehru-planetarium", "Nehru Planetarium", "/cms/planetarium",
     "/about-pmml/nehru-planetarium"),
    ("conference-facilities", "Conference Facilities", "/cms/conference-facilities",
     "/about-pmml/conference-facilities"),
    ("prime-ministers", "Prime Ministers of India", "/cms/prime-ministers", "/"),
    ("hindi-division", "Hindi Division", "/cms/hindi-division", "/about-pmml/hindi-division"),
]
# Saved as raw JSON only (site settings, not visitor content).
RAW_ONLY = [
    ("catalogue-sections", "/cms/catalogue-sections"),
    ("site-stats", "/cms/site-stats"),
    ("galleries", "/cms/galleries"),
]


def set_api_base(url: str) -> None:
    global API_BASE
    API_BASE = url.rstrip("/")


def get_json(path: str, params: dict[str, Any] | None = None) -> Any:
    query = f"?{urllib.parse.urlencode(params)}" if params else ""
    url = f"{API_BASE}{path}{query}"
    request = urllib.request.Request(
        url, headers={"Accept": "application/json", "User-Agent": "PMML-KB-export/1.0"}
    )
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return json.loads(response.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            if attempt == 2:
                raise RuntimeError(f"{url}: {exc}") from exc
            time.sleep(2 * (attempt + 1))
    return None


def list_page(payload: Any, key: str | None) -> tuple[list[Any], dict[str, Any]]:
    data = payload.get("data") if isinstance(payload, dict) else None
    rows = data.get(key) if key and isinstance(data, dict) else data
    pagination = payload.get("pagination") or (
        data.get("pagination") if isinstance(data, dict) else None
    )
    return (rows if isinstance(rows, list) else []), (pagination or {})


def fetch_all(path: str, key: str | None) -> tuple[list[Any], int, list[Any]]:
    """(rows, CMS total, raw pages)."""
    rows: list[Any] = []
    raw: list[Any] = []
    page, last_page, total = 1, 1, 0
    while page <= min(last_page, MAX_PAGES):
        payload = get_json(path, {"per_page": PER_PAGE, "page": page, "sort": "newest"})
        raw.append(payload)
        page_rows, pagination = list_page(payload, key)
        rows.extend(page_rows)
        last_page = int(pagination.get("last_page") or 1)
        total = int(pagination.get("total") or len(rows))
        page += 1
    return rows, total, raw


def clean(value: Any) -> str:
    text = re.sub(r"<[^>]+>", " ", str(value))
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def label(key: str) -> str:
    return key.replace("_", " ").strip().capitalize()


def render_fields(item: dict[str, Any], indent: str = "") -> list[str]:
    lines = []
    for key, value in item.items():
        if key in SKIP_FIELDS or key == "title" or value in (None, "", [], {}):
            continue
        if isinstance(value, dict):
            lines.append(f"{indent}- {label(key)}:")
            lines += render_fields(value, indent + "  ")
        elif isinstance(value, list):
            if all(not isinstance(entry, dict | list) for entry in value):
                lines.append(f"{indent}- {label(key)}: {', '.join(clean(v) for v in value)}")
            else:
                lines.append(f"{indent}- {label(key)}:")
                for entry in value:
                    if isinstance(entry, dict):
                        name = clean(entry.get("title") or entry.get("name") or "Item")
                        lines.append(f"{indent}  - {name}")
                        lines += render_fields(entry, indent + "    ")
        elif key in LINK_FIELDS:
            lines.append(f"{indent}- {label(key)} link: {clean(value)}")
        else:
            lines.append(f"{indent}- {label(key)}: {clean(value)}")
    return lines


def item_title(item: dict[str, Any]) -> str:
    return clean(item.get("title") or item.get("name") or item.get("caption") or "Untitled")


def write_doc(
    out: Path, name: str, title: str, page: str, body: list[str], total: int | None
) -> None:
    today = date.today().isoformat()
    head = [f"# {title}", "", f"Source: {SITE}{page} (PMML CMS export, {today})."]
    if total is not None:
        head.append(f"Total items in this listing on {today}: {total}.")
    text = "\n".join([*head, "", *body]).rstrip() + "\n"
    (out / f"{name}.md").write_text(text, encoding="utf-8")
    metadata = {
        "metadataAttributes": {
            "title": title,
            "source_url": f"{SITE}{page}",
            "document_key": f"cms-{name}",
            "source_type": "cms_listing",
        }
    }
    (out / f"{name}.md.metadata.json").write_text(
        json.dumps(metadata, indent=2, ensure_ascii=False), encoding="utf-8"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    root = Path(__file__).resolve().parents[2]
    parser.add_argument("--out", type=Path, default=root / "pmml_kb_additions" / "09-cms-listings")
    parser.add_argument("--raw", type=Path, default=root / "cms_export_raw")
    parser.add_argument("--api", default=API_BASE, help="CMS API base URL")
    args = parser.parse_args()
    set_api_base(args.api)
    args.out.mkdir(parents=True, exist_ok=True)
    args.raw.mkdir(parents=True, exist_ok=True)

    totals: list[tuple[str, int, str]] = []
    failures: list[str] = []
    for name, title, path, key, page in LISTS:
        try:
            rows, total, raw = fetch_all(path, key)
        except RuntimeError as exc:
            failures.append(str(exc))
            print(f"FAILED {title}: {exc}", file=sys.stderr)
            continue
        (args.raw / f"{name}.json").write_text(
            json.dumps(raw, indent=1, ensure_ascii=False), encoding="utf-8"
        )
        body = []
        for row in rows:
            if isinstance(row, dict):
                body += [f"## {item_title(row)}", *render_fields(row), ""]
        write_doc(args.out, name, title, page, body, total)
        totals.append((title, total, page))
        print(f"{title}: {total} items")

    for name, title, path, page in PAGES:
        try:
            payload = get_json(path)
        except RuntimeError as exc:
            failures.append(str(exc))
            print(f"FAILED {title}: {exc}", file=sys.stderr)
            continue
        (args.raw / f"{name}.json").write_text(
            json.dumps(payload, indent=1, ensure_ascii=False), encoding="utf-8"
        )
        data = payload.get("data") if isinstance(payload, dict) else None
        if isinstance(data, list):
            body = []
            for row in data:
                if isinstance(row, dict):
                    body += [f"## {item_title(row)}", *render_fields(row), ""]
        elif isinstance(data, dict):
            body = render_fields(data)
        else:
            body = []
        write_doc(args.out, name, title, page, body, None)
        print(f"{title}: saved")

    for name, path in RAW_ONLY:
        try:
            (args.raw / f"{name}.json").write_text(
                json.dumps(get_json(path), indent=1, ensure_ascii=False), encoding="utf-8"
            )
        except RuntimeError as exc:
            failures.append(str(exc))

    summary = [
        "| Listing | Items | Page |",
        "|---|---|---|",
        *(f"| {title} | {total} | {SITE}{page} |" for title, total, page in totals),
    ]
    write_doc(args.out, "cms-listing-totals", "PMML website listings: item counts", "/",
              summary, None)
    print(f"\nMarkdown: {args.out}\nRaw JSON: {args.raw}")
    if failures:
        print(f"{len(failures)} request(s) failed; see messages above.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
