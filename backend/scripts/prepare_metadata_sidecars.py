import argparse
import json
from pathlib import Path
from urllib.parse import urlparse


def valid_public_url(value):
    if not isinstance(value, str):
        return None
    parsed = urlparse(value.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return None
    return value.strip()


def prepare_sidecars(knowledge_root: Path, manifest_path: Path, write: bool = False):
    knowledge_root = Path(knowledge_root)
    metadata_root = knowledge_root / "metadata"
    records = []
    missing_urls = []

    for markdown_path in sorted(knowledge_root.glob("*/**/*.md")):
        metadata_path = metadata_root / f"{markdown_path.stem}.json"
        metadata = {}
        if metadata_path.exists():
            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))

        urls = metadata.get("source_urls", [])
        if isinstance(urls, str):
            urls = [urls]
        source_url = next((valid_public_url(value) for value in urls), None)
        if source_url is None:
            missing_urls.append(str(markdown_path.relative_to(knowledge_root)).replace("\\", "/"))

        approval_status = metadata.get("approval_status", metadata.get("approved_status", "pending_review"))
        payload = {
            "metadataAttributes": {
                "title": metadata.get("title") or markdown_path.stem.replace("-", " ").title(),
                "source_url": source_url,
                "category": metadata.get("category", markdown_path.parent.name),
                "source_type": metadata.get("source_type", "pmml_website"),
                "approval_status": approval_status,
            }
        }
        sidecar_path = markdown_path.with_name(f"{markdown_path.name}.metadata.json")
        record = {
            "markdown_file": str(markdown_path.relative_to(knowledge_root)).replace("\\", "/"),
            "sidecar_file": str(sidecar_path.relative_to(knowledge_root)).replace("\\", "/"),
            **payload["metadataAttributes"],
        }
        records.append((sidecar_path, payload, record))

    if write:
        for sidecar_path, payload, _ in records:
            sidecar_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        manifest_path.write_text(json.dumps({"documents": [item[2] for item in records], "missing_public_urls": missing_urls}, indent=2) + "\n", encoding="utf-8")

    return {"documents": [item[2] for item in records], "missing_public_urls": missing_urls}


def main():
    parser = argparse.ArgumentParser(description="Prepare offline Bedrock metadata sidecars.")
    parser.add_argument("--knowledge-root", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    result = prepare_sidecars(args.knowledge_root, args.manifest, write=args.write)
    print(json.dumps({"documents": len(result["documents"]), "missing_public_urls": result["missing_public_urls"]}, indent=2))


if __name__ == "__main__":
    main()