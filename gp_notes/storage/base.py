"""The object-store contract, and the mirror that maps local files onto it.

The pipeline always works on local files (`data/`, `output/`). When cloud
storage is configured, `CloudMirror` keeps those folders in step with a
container / bucket:

    data/pdfs/Fund IV Q2.pdf          <->  <prefix>data/pdfs/Fund IV Q2.pdf
    data/pdfs/Fund IV Q2.llamaparse.md <->  <prefix>data/pdfs/Fund IV Q2.llamaparse.md
    output/runs/..._consolidated.csv   <->  <prefix>output/runs/..._consolidated.csv

* `push(path)` uploads a file right after it is written.
* `pull(path)` downloads a file that is missing locally but exists remotely.
* `sync_down(folder)` brings a whole folder down (e.g. on a new machine).

Uploads are best-effort: a failed upload is logged and retried on the next
`gp-notes sync --up`, never fatal to a run, because the local copy is intact.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path


class ObjectStore(ABC):
    """Minimal blob API. Keys use forward slashes."""

    name = "base"

    @abstractmethod
    def upload(self, local: Path, key: str) -> None: ...

    @abstractmethod
    def download(self, key: str, local: Path) -> bool:
        """Download to `local`. Returns False when the key does not exist."""

    @abstractmethod
    def exists(self, key: str) -> bool: ...

    @abstractmethod
    def size(self, key: str) -> int | None:
        """Size in bytes, or None when missing."""

    @abstractmethod
    def list(self, prefix: str) -> list[str]:
        """All keys under `prefix` (recursive)."""

    @abstractmethod
    def describe(self) -> str:
        """Human-readable location, e.g. 'azure://account/container/prefix'."""

    def test(self) -> str:
        """Write, read back and delete a small probe object."""
        import tempfile
        probe = ".gp-notes-connection-test"
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "probe.txt"
            src.write_text("ok")
            self.upload(src, probe)
            back = Path(tmp) / "back.txt"
            if not self.download(probe, back) or back.read_text() != "ok":
                raise RuntimeError("wrote a test object but could not read it back")
        self.delete(probe)
        return f"Read/write OK at {self.describe()}"

    def delete(self, key: str) -> None:  # optional; used by test()
        pass


class CloudMirror:
    """Maps local paths under data_dir / output_dir to object keys."""

    enabled = True

    def __init__(self, store: ObjectStore, data_dir: Path, output_dir: Path, prefix: str = ""):
        self.store = store
        self.roots = {"data": Path(data_dir).resolve(), "output": Path(output_dir).resolve()}
        self.prefix = (prefix or "").strip("/")
        self.prefix = f"{self.prefix}/" if self.prefix else ""

    # ── path <-> key ─────────────────────────────────────────────────────────
    def key_for(self, local: Path) -> str | None:
        local = Path(local).resolve()
        for name, root in self.roots.items():
            if local == root or root in local.parents:
                return f"{self.prefix}{name}/{local.relative_to(root).as_posix()}"
        return None

    def local_for(self, key: str) -> Path | None:
        rel = key[len(self.prefix):] if key.startswith(self.prefix) else key
        name, _, rest = rel.partition("/")
        root = self.roots.get(name)
        return root / rest if root is not None and rest else None

    # ── operations ───────────────────────────────────────────────────────────
    def push(self, local: Path) -> bool:
        """Upload `local` (best-effort). Returns True on success."""
        local = Path(local)
        key = self.key_for(local)
        if key is None or not local.is_file():
            return False
        try:
            self.store.upload(local, key)
            return True
        except Exception as e:
            print(f"  WARNING: upload to {self.store.name} failed for {local.name}: {e}")
            return False

    def pull(self, local: Path) -> bool:
        """Make sure `local` exists, downloading it if needed. True if it now exists."""
        local = Path(local)
        if local.exists():
            return True
        key = self.key_for(local)
        if key is None:
            return False
        try:
            return self.store.download(key, local)
        except Exception as e:
            print(f"  WARNING: download from {self.store.name} failed for {local.name}: {e}")
            return False

    def remote_files(self, local_dir: Path, suffix: str = "") -> list[Path]:
        """Local paths of every remote object under `local_dir` (whether or not present locally)."""
        key = self.key_for(local_dir)
        if key is None:
            return []
        try:
            keys = self.store.list(key.rstrip("/") + "/")
        except Exception as e:
            print(f"  WARNING: listing {self.store.name} failed: {e}")
            return []
        out = [self.local_for(k) for k in keys if k.endswith(suffix)]
        return [p for p in out if p is not None]

    def sync_down(self, local_dir: Path, suffix: str = "") -> int:
        """Download every remote file under `local_dir` missing locally. Returns the count."""
        n = 0
        for path in self.remote_files(local_dir, suffix):
            if not path.exists() and self.pull(path):
                n += 1
        return n

    # Machine-local state that is never mirrored: web-app job folders and live status files.
    _LOCAL_ONLY = ("jobs", "pipeline_status.json", "results.ndjson")

    def sync_up(self, local_dir: Path) -> int:
        """Upload every local file under `local_dir` that is missing or differs in size remotely."""
        n = 0
        for path in Path(local_dir).rglob("*"):
            if (not path.is_file() or path.suffix in (".part", ".tmp", ".bak")
                    or any(part in self._LOCAL_ONLY for part in path.relative_to(local_dir).parts)):
                continue
            key = self.key_for(path)
            if key and self.store.size(key) != path.stat().st_size and self.push(path):
                n += 1
        return n

    def describe(self) -> str:
        return self.store.describe()


class LocalOnly:
    """Stand-in when no cloud storage is configured: every operation is a no-op."""

    enabled = False

    def push(self, local: Path) -> bool:
        return False

    def pull(self, local: Path) -> bool:
        return Path(local).exists()

    def remote_files(self, local_dir: Path, suffix: str = "") -> list[Path]:
        return []

    def sync_down(self, local_dir: Path, suffix: str = "") -> int:
        return 0

    def sync_up(self, local_dir: Path) -> int:
        return 0

    def describe(self) -> str:
        return "local disk only"
