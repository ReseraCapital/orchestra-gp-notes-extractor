"""Optional cloud storage for PDFs, parsed markdown and results (Azure Blob or S3).

    mirror = build_mirror(settings)
    mirror.push(path)      # after writing a file
    mirror.pull(path)      # before reading one that may only exist in the cloud

With `storage.type: local` (the default) `build_mirror` returns a no-op mirror,
so callers never need to check whether cloud storage is on.
"""

from __future__ import annotations

from gp_notes.storage.base import CloudMirror, LocalOnly, ObjectStore

_cache: dict[tuple, CloudMirror | LocalOnly] = {}


def build_store(settings) -> ObjectStore | None:
    s = settings.storage
    kind = (s.type or "local").lower()
    if kind == "local":
        return None
    if kind == "azure":
        from gp_notes.storage.azure import AzureBlobStore
        return AzureBlobStore(container=s.azure.get("container", ""),
                              account_url=s.azure.get("account_url") or None)
    if kind == "s3":
        from gp_notes.storage.s3 import S3Store
        return S3Store(bucket=s.s3.get("bucket", ""), region=s.s3.get("region") or None,
                       endpoint_url=s.s3.get("endpoint_url") or None)
    raise ValueError(f"Unknown storage.type {s.type!r} (expected local, azure or s3)")


def build_mirror(settings) -> CloudMirror | LocalOnly:
    """The mirror for these settings (cached per configuration, so clients are reused)."""
    s = settings.storage
    key = (s.type, s.prefix, tuple(sorted(s.azure.items())), tuple(sorted(s.s3.items())),
           str(settings.data_dir), str(settings.output_dir))
    if key not in _cache:
        store = build_store(settings)
        _cache[key] = (LocalOnly() if store is None
                       else CloudMirror(store, settings.data_dir, settings.output_dir, s.prefix))
    return _cache[key]


__all__ = ["CloudMirror", "LocalOnly", "ObjectStore", "build_mirror", "build_store"]
