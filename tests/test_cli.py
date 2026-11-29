from hashlib import sha256
import json

import httpx
import pytest

from recall import cli
from recall.api_client import ApiClient, RecallError
from conftest import make_pdf


@pytest.fixture
def cli_api(api, monkeypatch):
    monkeypatch.setattr(cli, "ApiClient", lambda url: ApiClient(url, http_client=api))
    return api


def test_health_and_empty_library(cli_api, capsys):
    assert cli.main(["health"]) == 0
    assert "Ready:" in capsys.readouterr().out
    assert cli.main(["documents"]) == 0
    output = capsys.readouterr().out
    assert "0 searchable passages" in output and "empty" in output


def test_one_command_pdf_search_preserves_sources_and_is_idempotent(cli_api, sample_pdf, tmp_path, capsys):
    pdf = tmp_path / "notes with spaces.pdf"
    pdf.write_bytes(sample_pdf)
    args = ["--json", "search", "How can a machine failure be handled?", "--file", str(pdf), "--top-k", "2"]
    assert cli.main(args) == 0
    first = json.loads(capsys.readouterr().out)
    assert first["document"]["document_id"] == sha256(sample_pdf).hexdigest()
    assert len(first["results"]) == 2 and not first["duplicate"]
    assert all(r["filename"] == pdf.name and r["text"] and 1 <= r["page_number"] <= 4 for r in first["results"])
    before = cli_api.get("/documents").json()["passage_count"]
    assert cli.main(args) == 0
    second = json.loads(capsys.readouterr().out)
    assert second["duplicate"] and second["document"] == first["document"]
    assert cli_api.get("/documents").json()["passage_count"] == before


@pytest.mark.parametrize(("flags", "ordering"), [
    ([], "\nOriginal source passages, ordered by cosine similarity (not a confidence percentage).\n"),
    (["--rerank"], "\nOriginal source passages, ordered by MiniLM-L2 reranker relevance. "
                   "Cosine similarity is not a confidence percentage.\n"),
])
def test_human_output_includes_source_text_and_page(cli_api, tmp_path, capsys, flags, ordering):
    pdf = tmp_path / "storage.pdf"
    pdf.write_bytes(make_pdf(["persistent storage survives container replacement"]))
    assert cli.main(["search", "How is data retained?", "--file", str(pdf), *flags]) == 0
    output = capsys.readouterr()
    assert "Processing storage.pdf" in output.err
    assert "Ready: storage.pdf" in output.out
    assert "storage.pdf | Page 1" in output.out
    assert "persistent storage survives container replacement" in output.out
    assert ordering in output.out
    assert "Cosine similarity:" in output.out


def test_demo_uses_real_api_boundary_without_streamlit(cli_api, monkeypatch, tmp_path, capsys):
    pdf = tmp_path / "demo.pdf"
    pdf.write_bytes(make_pdf(["cloud replicas keep a service available"]))
    assert cli.main(["--json", "demo", "--file", str(pdf)]) == 0
    body = json.loads(capsys.readouterr().out)
    assert body["question"] == cli.DEMO_QUESTION
    assert body["document"]["filename"] == "demo.pdf" and body["results"]


def test_scoped_search_excludes_other_documents(cli_api, tmp_path, capsys):
    first = tmp_path / "replication.pdf"
    second = tmp_path / "storage.pdf"
    first.write_bytes(make_pdf(["replicas protect against failure"]))
    second.write_bytes(make_pdf(["volumes persist beyond replacement"]))
    assert cli.main(["ingest", str(first)]) == 0
    capsys.readouterr()
    assert cli.main(["--json", "search", "replicas", "--file", str(second), "--top-k", "10"]) == 0
    body = json.loads(capsys.readouterr().out)
    assert len(body["results"]) == 1
    assert body["results"][0]["filename"] == "storage.pdf"


def test_unknown_document_does_not_fall_back_to_entire_library(cli_api, tmp_path, capsys):
    pdf = tmp_path / "notes.pdf"
    pdf.write_bytes(make_pdf(["cloud replicas"]))
    assert cli.main(["ingest", str(pdf)]) == 0
    capsys.readouterr()
    assert cli.main(["--json", "search", "cloud", "--document-id", "0" * 64]) == 0
    assert json.loads(capsys.readouterr().out)["results"] == []


@pytest.mark.parametrize("arguments", [
    ["search", "   "], ["search", "cloud", "--top-k", "0"], ["search", "cloud", "--top-k", "11"],
    ["search", "cloud", "--top-k", "2.5"], ["search", "cloud", "--document-id", "bad"],
    ["--wait", "-1", "health"], ["--wait", "nan", "health"], ["--wait", "inf", "health"],
    ["ingest", "missing-file.pdf"],
])
def test_invalid_arguments_fail_before_network(arguments, monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("Invalid CLI input must not contact the backend")
    monkeypatch.setattr(cli, "ApiClient", unexpected)
    with pytest.raises(SystemExit) as exc:
        cli.main(arguments)
    assert exc.value.code == 2


def test_invalid_pdf_has_useful_error_and_never_reports_ready(cli_api, tmp_path, capsys):
    pdf = tmp_path / "invalid.pdf"
    pdf.write_bytes(b"not a PDF")
    assert cli.main(["ingest", str(pdf)]) == 1
    output = capsys.readouterr()
    assert "valid PDF" in output.err and "Ready:" not in output.out


def test_unavailable_backend_returns_nonzero_without_traceback(monkeypatch, capsys):
    def refused(request):
        raise httpx.ConnectError("connection refused", request=request)
    transport = httpx.MockTransport(refused)
    with httpx.Client(base_url="http://api", transport=transport) as client:
        monkeypatch.setattr(cli, "ApiClient", lambda url: ApiClient(url, http_client=client))
        assert cli.main(["health"]) == 1
    output = capsys.readouterr()
    assert "Cannot reach Recall" in output.err and "Traceback" not in output.err


def test_not_ready_health_is_json_and_exit_one(monkeypatch, capsys):
    transport = httpx.MockTransport(lambda request: httpx.Response(503, json={
        "ready": False, "api": "running", "phase": "loading_model", "detail": "Loading model."
    }))
    with httpx.Client(base_url="http://api", transport=transport) as client:
        monkeypatch.setattr(cli, "ApiClient", lambda url: ApiClient(url, http_client=client))
        assert cli.main(["--json", "health"]) == 1
    assert json.loads(capsys.readouterr().out)["ready"] is False


def test_readiness_wait_transitions_and_deadline(monkeypatch):
    clock = [0.0]
    monkeypatch.setattr("recall.api_client.time.monotonic", lambda: clock[0])
    monkeypatch.setattr("recall.api_client.time.sleep", lambda seconds: clock.__setitem__(0, clock[0] + seconds))
    calls = []

    def warming(request):
        calls.append(request)
        return httpx.Response(200 if len(calls) > 1 else 503, json={
            "ready": len(calls) > 1, "phase": "loading_model", "detail": "Loading model."
        })
    with httpx.Client(base_url="http://api", transport=httpx.MockTransport(warming)) as client:
        assert ApiClient("http://api", http_client=client).wait_until_ready(2)["ready"]
    with httpx.Client(base_url="http://api", transport=httpx.MockTransport(lambda r: httpx.Response(503, json={
        "ready": False, "detail": "Database unavailable."
    }))) as client:
        with pytest.raises(RecallError, match="not ready within 2s"):
            ApiClient("http://api", http_client=client).wait_until_ready(2)


def test_upload_timeout_warns_about_inflight_processing(tmp_path):
    pdf = tmp_path / "notes.pdf"
    pdf.write_bytes(b"%PDF-sample")

    def timeout(request):
        raise httpx.ReadTimeout("processing", request=request)
    with httpx.Client(base_url="http://api", transport=httpx.MockTransport(timeout)) as client:
        with pytest.raises(RecallError, match="may still be running"):
            ApiClient("http://api", http_client=client).ingest(pdf)
