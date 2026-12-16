import json

from scripts.prepare_metadata_sidecars import prepare_sidecars, valid_public_url


def test_valid_public_url_rejects_unsafe_values():
    assert valid_public_url("https://pmml.gov.in/page") == "https://pmml.gov.in/page"
    assert valid_public_url("s3://bucket/key") is None
    assert valid_public_url("javascript:alert(1)") is None


def test_prepare_sidecars_maps_metadata_without_changing_markdown(tmp_path):
    root = tmp_path / "knowledge"
    section = root / "01-about-pmml"
    metadata = root / "metadata"
    section.mkdir(parents=True)
    metadata.mkdir()
    markdown = section / "about-pmml.md"
    markdown.write_text("# About PMML\n", encoding="utf-8")
    (metadata / "about-pmml.json").write_text(json.dumps({
        "title": "About PMML",
        "category": "about-pmml",
        "source_urls": ["https://pmml.gov.in/about"],
        "approved_status": "pending_review",
    }), encoding="utf-8")

    manifest = tmp_path / "manifest.json"
    result = prepare_sidecars(root, manifest, write=True)

    sidecar = section / "about-pmml.md.metadata.json"
    assert json.loads(sidecar.read_text(encoding="utf-8"))["metadataAttributes"]["source_url"] == "https://pmml.gov.in/about"
    assert markdown.read_text(encoding="utf-8") == "# About PMML\n"
    assert result["missing_public_urls"] == []
    assert json.loads(manifest.read_text(encoding="utf-8"))["documents"][0]["sidecar_file"] == "01-about-pmml/about-pmml.md.metadata.json"


def test_prepare_sidecars_reports_missing_public_url(tmp_path):
    root = tmp_path / "knowledge"
    section = root / "01-about-pmml"
    (root / "metadata").mkdir(parents=True)
    section.mkdir()
    (section / "about-pmml.md").write_text("content", encoding="utf-8")

    result = prepare_sidecars(root, tmp_path / "manifest.json")

    assert result["missing_public_urls"] == ["01-about-pmml/about-pmml.md"]