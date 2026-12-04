"""Document sources: local folder and FactSet (HTTP mocked)."""

import json

import pytest

from gp_notes.sources.base import safe_filename
from gp_notes.sources.factset import FactSetConfigError, FactSetSource
from gp_notes.sources.local import LocalFolderSource

PDF_BYTES = b"%PDF-1.4\n%fake\n"


class _Resp:
    def __init__(self, status=200, payload=None, content=b"", headers=None):
        self.status_code = status
        self._payload = payload
        self._content = content
        self.headers = headers or {}
        self.text = json.dumps(payload) if payload is not None else ""

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def iter_content(self, chunk_size=1):
        yield self._content


def _factset_cfg(**overrides):
    cfg = {
        "auth": {"method": "api_key", "username": "USER-123", "api_key": "k"},
        "search": {"path": "/docs/v1/search", "params": {"start": "{since}", "end": "{until}"},
                   "results_path": "data",
                   "pagination": {"type": "offset", "page_size": 2}},
        "fields": {"id": "id", "title": "headline", "filename": "name",
                   "date": "meta.date", "fund_name": "entity"},
        "download": {"path": "/docs/v1/files/{id}"},
        "filters": {"title_excludes_any": ["capital call"]},
    }
    cfg.update(overrides)
    return cfg


def test_safe_filename():
    assert safe_filename("Fund IV: Q3/2026", "x") == "Fund IV_ Q3_2026.pdf"
    assert safe_filename("", "abc") == "abc.pdf"


def test_local_source_fetch_and_manifest(tmp_path):
    src_dir = tmp_path / "in"
    src_dir.mkdir()
    (src_dir / "Example Fund IV Q2 2026.pdf").write_bytes(PDF_BYTES)
    source = LocalFolderSource(tmp_path / "cache", src_dir)
    docs = source.list_documents()
    assert [d.filename for d in docs] == ["Example Fund IV Q2 2026.pdf"]
    path = source.fetch(docs[0])
    assert path.read_bytes() == PDF_BYTES
    cached = source.cached_documents()
    assert cached[0].local_path == str(path)


def test_factset_requires_endpoint_config(tmp_path):
    with pytest.raises(FactSetConfigError, match="search.path"):
        FactSetSource(tmp_path, {"auth": {"username": "u", "api_key": "k"}})


def test_factset_requires_credentials(tmp_path):
    cfg = _factset_cfg(auth={"method": "api_key", "username": "", "api_key": ""})
    with pytest.raises(FactSetConfigError, match="USERNAME-SERIAL"):
        FactSetSource(tmp_path, cfg)


def test_factset_paginates_maps_filters_and_downloads(tmp_path, monkeypatch):
    source = FactSetSource(tmp_path, _factset_cfg())
    assert source.session.auth == ("USER-123", "k")
    pages = [
        {"data": [{"id": 1, "headline": "Example IV Q2 Letter", "name": "ex4_q2",
                   "meta": {"date": "2026-07-15T00:00:00Z"}, "entity": "Example Partners IV"},
                  {"id": 2, "headline": "Capital Call Notice", "name": "call"}]},
        {"data": [{"id": 3, "headline": "Example V Q2 Letter"}]},
    ]
    calls = []

    def fake_request(method, url, timeout=None, params=None, json=None, headers=None, stream=False):
        calls.append((method, url, params))
        if url.endswith("/search"):
            return _Resp(payload=pages[params["_paginationOffset"] // 2])
        return _Resp(content=PDF_BYTES, headers={"Content-Type": "application/pdf"})

    monkeypatch.setattr(source.session, "request", fake_request)
    docs = source.list_documents(since="2026-07-01", until="2026-09-30")

    assert [d.doc_id for d in docs] == ["1", "3"]                 # capital call filtered out
    assert docs[0].filename == "ex4_q2.pdf"
    assert docs[0].report_date == "2026-07-15"
    assert docs[0].fund_name == "Example Partners IV"
    assert docs[1].filename == "Example V Q2 Letter.pdf"          # falls back to title
    assert calls[0][2]["start"] == "2026-07-01"

    path = source.fetch(docs[0])
    assert path.read_bytes() == PDF_BYTES
    assert calls[-1][1] == "https://api.factset.com/docs/v1/files/1"


def test_factset_rejects_non_pdf_download(tmp_path, monkeypatch):
    source = FactSetSource(tmp_path, _factset_cfg())
    monkeypatch.setattr(source.session, "request",
                        lambda *a, **k: _Resp(content=b"<html>login</html>",
                                              headers={"Content-Type": "text/html"}))
    from gp_notes.sources.base import SourceDocument
    with pytest.raises(ValueError, match="did not return a PDF"):
        source.fetch(SourceDocument(doc_id="9", filename="x.pdf", source="factset"))
    assert not (tmp_path / "x.pdf").exists()


def test_factset_auth_error_is_explained(tmp_path, monkeypatch):
    source = FactSetSource(tmp_path, _factset_cfg())
    monkeypatch.setattr(source.session, "request", lambda *a, **k: _Resp(status=401, payload={}))
    with pytest.raises(PermissionError, match="entitled"):
        source.list_documents()
