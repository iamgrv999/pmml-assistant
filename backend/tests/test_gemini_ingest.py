from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from scripts import gemini_ingest


@pytest.fixture
def settings():
    return SimpleNamespace(
        GEMINI_API_KEY="secret-test-key",
        GEMINI_FILE_SEARCH_STORE="fileSearchStores/pmml",
    )


@pytest.fixture
def client():
    mocked = MagicMock()
    mocked.file_search_stores = MagicMock()
    mocked.operations = MagicMock()
    return mocked


def test_create_store_prints_resource_name(settings, client, capsys):
    settings.GEMINI_FILE_SEARCH_STORE = None
    client.file_search_stores.create.return_value = SimpleNamespace(name="fileSearchStores/new")

    assert gemini_ingest.create_store(client, settings) == 0

    assert capsys.readouterr().out.strip() == "fileSearchStores/new"
    config = client.file_search_stores.create.call_args.kwargs["config"]
    assert config.display_name == gemini_ingest.STORE_DISPLAY_NAME


def test_create_store_refuses_duplicate_without_force(settings, client, capsys):
    assert gemini_ingest.create_store(client, settings) == 0

    client.file_search_stores.create.assert_not_called()
    assert capsys.readouterr().out.strip() == settings.GEMINI_FILE_SEARCH_STORE


def test_create_store_force_creates_new_store(settings, client, capsys):
    client.file_search_stores.create.return_value = SimpleNamespace(name="fileSearchStores/forced")

    assert gemini_ingest.create_store(client, settings, force=True) == 0

    client.file_search_stores.create.assert_called_once()
    assert capsys.readouterr().out.strip() == "fileSearchStores/forced"


def test_missing_file_is_rejected(settings, client, tmp_path, capsys):
    args = SimpleNamespace(file=str(tmp_path / "missing.pdf"), public_url=None, display_name=None, category=None, mime_type=None)

    assert gemini_ingest.upload_file(client, settings, args) == 1
    assert "does not exist" in capsys.readouterr().err
    client.file_search_stores.upload_to_file_search_store.assert_not_called()


def test_unsupported_file_type_is_rejected(settings, client, tmp_path, capsys):
    path = tmp_path / "secret.exe"
    path.write_bytes(b"not uploaded")
    args = SimpleNamespace(file=str(path), public_url=None, display_name=None, category=None, mime_type=None)

    assert gemini_ingest.upload_file(client, settings, args) == 1
    assert "not supported" in capsys.readouterr().err
    client.file_search_stores.upload_to_file_search_store.assert_not_called()


def test_missing_configured_store_is_rejected(settings, client, tmp_path, capsys):
    settings.GEMINI_FILE_SEARCH_STORE = None
    path = tmp_path / "document.txt"
    path.write_text("private content", encoding="utf-8")
    args = SimpleNamespace(file=str(path), public_url=None, display_name=None, category=None, mime_type=None)

    assert gemini_ingest.upload_file(client, settings, args) == 1
    assert "not configured" in capsys.readouterr().err


def test_successful_upload_sends_safe_metadata_and_waits(
    settings, client, tmp_path, monkeypatch, capsys
):
    path = tmp_path / "museum.txt"
    path.write_text("approved content that must not be printed", encoding="utf-8")
    operation = SimpleNamespace(done=True, error=None)
    client.file_search_stores.upload_to_file_search_store.return_value = operation
    args = SimpleNamespace(
        file=str(path),
        public_url="https://pmml.gov.in/museum",
        display_name="Museum guide",
        category="museum",
        mime_type="text/plain",
    )
    monkeypatch.setattr(gemini_ingest, "MANIFEST_PATH", tmp_path / "manifest.json")

    assert gemini_ingest.upload_file(client, settings, args) == 0

    kwargs = client.file_search_stores.upload_to_file_search_store.call_args.kwargs
    assert kwargs["file_search_store_name"] == settings.GEMINI_FILE_SEARCH_STORE
    metadata = {item.key: item.string_value for item in kwargs["config"].custom_metadata}
    assert metadata == {
        "approval_status": "approved",
        "source_type": "pmml_public_document",
        "public_url": "https://pmml.gov.in/museum",
        "category": "museum",
    }
    output = capsys.readouterr().out
    assert "successfully" in output
    assert "approved content" not in output


def test_failed_indexing_is_safe(settings, client, tmp_path, capsys):
    path = tmp_path / "museum.txt"
    path.write_text("content", encoding="utf-8")
    client.file_search_stores.upload_to_file_search_store.return_value = SimpleNamespace(
        done=True, error=SimpleNamespace(code="FAILED")
    )
    args = SimpleNamespace(file=str(path), public_url=None, display_name=None, category=None, mime_type=None)

    assert gemini_ingest.upload_file(client, settings, args) == 1
    assert "indexing failed" in capsys.readouterr().err


def test_polling_timeout_is_bounded(settings, client, tmp_path, monkeypatch, capsys):
    path = tmp_path / "museum.txt"
    path.write_text("content", encoding="utf-8")
    client.file_search_stores.upload_to_file_search_store.return_value = SimpleNamespace(done=False, error=None)
    client.operations.get.return_value = SimpleNamespace(done=False, error=None)
    args = SimpleNamespace(file=str(path), public_url=None, display_name=None, category=None, mime_type=None)
    clock = iter([0, 0, 61])
    monkeypatch.setattr(gemini_ingest.time, "monotonic", lambda: next(clock))
    monkeypatch.setattr(gemini_ingest.time, "sleep", lambda _: None)

    assert gemini_ingest.upload_file(client, settings, args) == 1
    assert "timed out" in capsys.readouterr().err


@pytest.mark.parametrize("value", ["javascript:alert(1)", "data:text/plain,bad", "file:///tmp/a", "C:\\private\\a.pdf", ""])
def test_unsafe_public_url_is_rejected(value):
    assert gemini_ingest.safe_public_url(value) is None


def test_safe_public_url_accepts_http_and_https():
    assert gemini_ingest.safe_public_url("http://pmml.gov.in/a") == "http://pmml.gov.in/a"
    assert gemini_ingest.safe_public_url("https://pmml.gov.in/a") == "https://pmml.gov.in/a"


def test_status_prints_store_counts(settings, client, capsys):
    client.file_search_stores.get.return_value = SimpleNamespace(
        name=settings.GEMINI_FILE_SEARCH_STORE,
        display_name="PMML Local Chatbot Knowledge",
        active_documents_count=4,
        pending_documents_count=2,
        failed_documents_count=1,
    )

    assert gemini_ingest.status(client, settings) == 0

    output = capsys.readouterr().out
    assert "store name: fileSearchStores/pmml" in output
    assert "display name: PMML Local Chatbot Knowledge" in output
    assert "active document count: 4" in output
    assert "pending document count: 2" in output
    assert "failed document count: 1" in output


def test_api_key_never_appears_in_output(settings, client, capsys):
    client.file_search_stores.create.return_value = SimpleNamespace(name="fileSearchStores/new")

    assert gemini_ingest.create_store(client, settings) == 0

    assert settings.GEMINI_API_KEY not in capsys.readouterr().out
