import argparse
import json
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

from google import genai
from google.genai import types

from app.config import Settings

STORE_DISPLAY_NAME = "PMML Local Chatbot Knowledge"
ALLOWED_EXTENSIONS = {".pdf", ".txt", ".md", ".docx"}
DEFAULT_POLL_TIMEOUT_SECONDS = 60
DEFAULT_POLL_INTERVAL_SECONDS = 1
MANIFEST_PATH = Path(__file__).resolve().parent.parent / ".gemini_ingest_manifest.json"


def safe_public_url(value: str | None) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    url = value.strip()
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return None
    return url


def require_api_key(settings: Settings) -> bool:
    if not settings.GEMINI_API_KEY:
        print("Gemini API key is not configured.", file=sys.stderr)
        return False
    return True


def resource_name(store: object) -> str | None:
    name = getattr(store, "name", None)
    return name if isinstance(name, str) and name else None


def create_store(client, settings: Settings, force: bool = False) -> int:
    if settings.GEMINI_FILE_SEARCH_STORE and not force:
        print(settings.GEMINI_FILE_SEARCH_STORE)
        return 0
    try:
        store = client.file_search_stores.create(
            config=types.CreateFileSearchStoreConfig(display_name=STORE_DISPLAY_NAME)
        )
        name = resource_name(store)
        if not name:
            print("Store creation returned an invalid response.", file=sys.stderr)
            return 1
        print(name)
        return 0
    except Exception:
        print("Unable to create the Gemini File Search store.", file=sys.stderr)
        return 1


def validate_upload_file(file_path: str | None) -> Path | None:
    if not file_path:
        print("--file is required.", file=sys.stderr)
        return None
    path = Path(file_path)
    if not path.exists() or not path.is_file():
        print("The upload file does not exist or is not a regular file.", file=sys.stderr)
        return None
    if path.suffix.casefold() not in ALLOWED_EXTENSIONS:
        print("The upload file type is not supported.", file=sys.stderr)
        return None
    return path


def custom_metadata(public_url: str | None, category: str | None) -> list:
    values = {
        "approval_status": "approved",
        "source_type": "pmml_public_document",
    }
    if public_url:
        values["public_url"] = public_url
    if category:
        values["category"] = category
    return [types.CustomMetadata(key=key, string_value=value) for key, value in values.items()]


def poll_indexing(client, operation, timeout_seconds=DEFAULT_POLL_TIMEOUT_SECONDS, poll_interval=DEFAULT_POLL_INTERVAL_SECONDS):
    deadline = time.monotonic() + timeout_seconds
    current = operation
    while True:
        if getattr(current, "done", False):
            return current
        if time.monotonic() >= deadline:
            return None
        time.sleep(poll_interval)
        current = client.operations.get(current)


def write_manifest(file_path: Path, display_name: str | None, public_url: str | None, category: str | None, store_name: str) -> None:
    entries = []
    if MANIFEST_PATH.exists():
        try:
            existing = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
            if isinstance(existing, list):
                entries = existing
        except (OSError, ValueError):
            entries = []
    entries.append({
        "filename": file_path.name,
        "display_name": display_name or file_path.name,
        "public_url": public_url,
        "category": category,
        "store": store_name,
    })
    MANIFEST_PATH.write_text(json.dumps(entries, indent=2), encoding="utf-8")


def upload_file(client, settings: Settings, args) -> int:
    path = validate_upload_file(args.file)
    if path is None:
        return 1
    if not settings.GEMINI_FILE_SEARCH_STORE:
        print("GEMINI_FILE_SEARCH_STORE is not configured.", file=sys.stderr)
        return 1
    public_url = safe_public_url(args.public_url)
    if args.public_url and public_url is None:
        print("--public-url must be a valid HTTP(S) URL.", file=sys.stderr)
        return 1

    try:
        operation = client.file_search_stores.upload_to_file_search_store(
            file_search_store_name=settings.GEMINI_FILE_SEARCH_STORE,
            file=path,
            config=types.UploadToFileSearchStoreConfig(
                display_name=args.display_name or path.name,
                mime_type=args.mime_type,
                custom_metadata=custom_metadata(public_url, args.category),
            ),
        )
        completed = poll_indexing(client, operation)
        if completed is None:
            print("Upload indexing timed out.", file=sys.stderr)
            return 1
        if getattr(completed, "error", None):
            print("Upload indexing failed.", file=sys.stderr)
            return 1
        write_manifest(path, args.display_name, public_url, args.category, settings.GEMINI_FILE_SEARCH_STORE)
        print(f"Uploaded {path.name} successfully.")
        return 0
    except Exception:
        print("Unable to upload or index the document.", file=sys.stderr)
        return 1


def status(client, settings: Settings) -> int:
    if not settings.GEMINI_FILE_SEARCH_STORE:
        print("GEMINI_FILE_SEARCH_STORE is not configured.", file=sys.stderr)
        return 1
    try:
        store = client.file_search_stores.get(name=settings.GEMINI_FILE_SEARCH_STORE)
        name = resource_name(store)
        display_name = getattr(store, "display_name", None)
        if not name or not isinstance(display_name, str):
            print("Store status returned an invalid response.", file=sys.stderr)
            return 1
        print(f"store name: {name}")
        print(f"display name: {display_name}")
        print(f"active document count: {getattr(store, 'active_documents_count', 0) or 0}")
        print(f"pending document count: {getattr(store, 'pending_documents_count', 0) or 0}")
        print(f"failed document count: {getattr(store, 'failed_documents_count', 0) or 0}")
        return 0
    except Exception:
        print("Unable to read the Gemini File Search store status.", file=sys.stderr)
        return 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Manage the PMML Gemini File Search store.")
    subparsers = parser.add_subparsers(dest="command", required=True)
    create = subparsers.add_parser("create-store")
    create.add_argument("--force", action="store_true")
    upload = subparsers.add_parser("upload")
    upload.add_argument("--file", required=True)
    upload.add_argument("--display-name")
    upload.add_argument("--public-url")
    upload.add_argument("--category")
    upload.add_argument("--mime-type")
    subparsers.add_parser("status")
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    settings = Settings()
    if not require_api_key(settings):
        return 1
    client = genai.Client(api_key=settings.GEMINI_API_KEY)
    if args.command == "create-store":
        return create_store(client, settings, args.force)
    if args.command == "upload":
        return upload_file(client, settings, args)
    return status(client, settings)


if __name__ == "__main__":
    raise SystemExit(main())
