"""Cloud storage mirroring, using a folder as a stand-in for a container / bucket.

The scenario that matters: machine A fetches and processes documents; machine B
(empty disk, same cloud storage) sees them, reuses the parsed markdown instead
of paying to parse again, and combines A's results.
"""

import shutil
from pathlib import Path

import pandas as pd

from gp_notes.parsing import parser as parser_module
from gp_notes.postprocess.combine import combine_and_write
from gp_notes.settings import Settings, StorageSettings
from gp_notes.sources import list_cached_documents
from gp_notes.sources.local import LocalFolderSource
from gp_notes.storage import CloudMirror, LocalOnly, ObjectStore

PDF = b"%PDF-1.4\n%test\n"


class FolderStore(ObjectStore):
    """An ObjectStore backed by a local folder."""
    name = "folder"

    def __init__(self, root: Path):
        self.root = root
        root.mkdir(parents=True, exist_ok=True)

    def upload(self, local, key):
        dest = self.root / key
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(local, dest)

    def download(self, key, local):
        src = self.root / key
        if not src.exists():
            return False
        local.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, local)
        return True

    def exists(self, key):
        return (self.root / key).exists()

    def size(self, key):
        p = self.root / key
        return p.stat().st_size if p.exists() else None

    def list(self, prefix):
        return sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob("*")
                      if p.is_file() and p.relative_to(self.root).as_posix().startswith(prefix))

    def delete(self, key):
        (self.root / key).unlink(missing_ok=True)

    def describe(self):
        return f"folder://{self.root}"


def _machine(tmp: Path, name: str, store: FolderStore):
    settings = Settings(client="demo", data_dir=tmp / name / "data", output_dir=tmp / name / "out",
                        storage=StorageSettings(type="folder", prefix="gp-notes"))
    return settings, CloudMirror(store, settings.data_dir, settings.output_dir, "gp-notes")


def test_key_mapping_round_trips(tmp_path):
    settings, mirror = _machine(tmp_path, "a", FolderStore(tmp_path / "cloud"))
    pdf = settings.pdf_dir / "Fund IV [Q2].pdf"
    key = mirror.key_for(pdf)
    assert key == "gp-notes/data/pdfs/Fund IV [Q2].pdf"
    assert mirror.local_for(key) == pdf.resolve()
    assert mirror.key_for(tmp_path / "elsewhere.txt") is None


def test_object_store_self_test(tmp_path):
    assert "Read/write OK" in FolderStore(tmp_path / "cloud").test()


def test_second_machine_sees_and_reuses_everything(tmp_path, monkeypatch):
    store = FolderStore(tmp_path / "cloud")
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    (inbox / "Fund IV Q2.pdf").write_bytes(PDF)

    # Machine A: fetch + parse (stubbed) -> both land in the cloud.
    a_settings, a_mirror = _machine(tmp_path, "a", store)
    src = LocalFolderSource(a_settings.pdf_dir, inbox, mirror=a_mirror)
    src.fetch(src.list_documents()[0])
    calls = []
    monkeypatch.setattr(parser_module, "_parse_docling", lambda p: calls.append(p) or "# parsed")
    parser_module.parse_pdf(a_settings.pdf_dir / "Fund IV Q2.pdf", parser="docling", mirror=a_mirror)
    assert store.exists("gp-notes/data/pdfs/Fund IV Q2.pdf")
    assert store.exists("gp-notes/data/pdfs/Fund IV Q2.md")
    assert store.exists("gp-notes/data/pdfs/manifest.json")

    # Machine B: empty disk, same storage.
    b_settings, b_mirror = _machine(tmp_path, "b", store)
    docs = list_cached_documents(b_settings.pdf_dir, b_mirror)
    assert [(d.filename, d.metadata["stored"]) for d in docs] == [("Fund IV Q2.pdf", "cloud")]
    md = parser_module.parse_pdf(b_settings.pdf_dir / "Fund IV Q2.pdf", parser="docling", mirror=b_mirror)
    assert md == "# parsed" and len(calls) == 1          # reused, not parsed again

    # A's results combine on B.
    row = {"ASSET_GUID": "A4", "HOLDING_GUID": "H1", "VALUATION_DATE": "2026-06-30",
           "PDF_FILENAME": "Fund IV Q2.pdf", "COMMENTARY": "ok", "SENTIMENT": 4}
    a_csv = a_settings.runs_dir / "Fund_IV_Q2_20260701_000000_results_consolidated.csv"
    a_csv.parent.mkdir(parents=True)
    pd.DataFrame([row]).to_csv(a_csv, index=False)
    a_mirror.push(a_csv)

    monkeypatch.setattr("gp_notes.storage.build_mirror", lambda s: b_mirror)
    result = combine_and_write(b_settings)
    assert result["rows"] == 1
    assert store.exists("gp-notes/output/combined_results.csv")


def test_sync_up_skips_machine_local_state(tmp_path):
    settings, mirror = _machine(tmp_path, "a", FolderStore(tmp_path / "cloud"))
    (settings.jobs_dir / "j1").mkdir(parents=True)
    (settings.jobs_dir / "j1" / "status.json").write_text("{}")
    settings.runs_dir.mkdir(parents=True)
    (settings.runs_dir / "x_results.csv").write_text("a\n1\n")
    assert mirror.sync_up(settings.output_dir) == 1
    assert mirror.sync_up(settings.output_dir) == 0       # unchanged -> nothing re-uploaded


def test_local_only_is_a_no_op(tmp_path):
    m = LocalOnly()
    assert m.push(tmp_path / "x") is False and m.remote_files(tmp_path) == [] and m.enabled is False


def test_s3_backend_against_moto(tmp_path, monkeypatch):
    """The real S3Store code against an in-process S3 emulator (skipped without moto)."""
    import pytest
    moto = pytest.importorskip("moto")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "test")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "test")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
    with moto.mock_aws():
        import boto3
        boto3.client("s3", region_name="us-east-1").create_bucket(Bucket="gp-notes-test")
        from gp_notes.storage.s3 import S3Store
        store = S3Store("gp-notes-test", region="us-east-1")
        assert "Read/write OK" in store.test()
        settings, mirror = _machine(tmp_path, "a", store)
        pdf = settings.pdf_dir / "Fund IV Q2.pdf"
        pdf.parent.mkdir(parents=True)
        pdf.write_bytes(PDF)
        assert mirror.push(pdf)
        assert store.size("gp-notes/data/pdfs/Fund IV Q2.pdf") == len(PDF)
        assert store.size("gp-notes/data/pdfs/missing.pdf") is None
        b_settings, b_mirror = _machine(tmp_path, "b", store)
        assert [p.name for p in b_mirror.remote_files(b_settings.pdf_dir, ".pdf")] == ["Fund IV Q2.pdf"]
        assert b_mirror.pull(b_settings.pdf_dir / "Fund IV Q2.pdf")
        assert (b_settings.pdf_dir / "Fund IV Q2.pdf").read_bytes() == PDF
