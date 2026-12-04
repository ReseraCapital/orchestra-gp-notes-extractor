"""Azure Blob Storage.

    storage:
      type: azure
      prefix: gp-notes
      azure:
        container: gp-notes
        account_url: https://<account>.blob.core.windows.net   # with az login / managed identity
        # or: set AZURE_STORAGE_CONNECTION_STRING in .env

Install: pip install -e ".[azure]"
"""

from __future__ import annotations

import os
from pathlib import Path

from gp_notes.storage.base import ObjectStore


class AzureBlobStore(ObjectStore):
    name = "azure"

    def __init__(self, container: str, account_url: str | None = None,
                 connection_string: str | None = None):
        try:
            from azure.storage.blob import BlobServiceClient
        except ImportError as e:
            raise RuntimeError('Azure storage needs: pip install -e ".[azure]"') from e
        if not container:
            raise ValueError("storage.azure.container is required")
        connection_string = connection_string or os.getenv("AZURE_STORAGE_CONNECTION_STRING")
        if connection_string:
            service = BlobServiceClient.from_connection_string(connection_string)
        elif account_url:
            from azure.identity import DefaultAzureCredential  # az login, managed identity, env vars
            service = BlobServiceClient(account_url=account_url, credential=DefaultAzureCredential())
        else:
            raise ValueError("Set AZURE_STORAGE_CONNECTION_STRING, or storage.azure.account_url "
                             "(signs in with az login / managed identity)")
        self.container = service.get_container_client(container)
        self._label = f"azure://{service.account_name}/{container}"

    def upload(self, local: Path, key: str) -> None:
        with open(local, "rb") as f:
            self.container.upload_blob(key, f, overwrite=True)

    def download(self, key: str, local: Path) -> bool:
        from azure.core.exceptions import ResourceNotFoundError
        local.parent.mkdir(parents=True, exist_ok=True)
        tmp = local.with_name(local.name + ".part")
        try:
            with open(tmp, "wb") as f:
                self.container.download_blob(key).readinto(f)
        except ResourceNotFoundError:
            tmp.unlink(missing_ok=True)
            return False
        tmp.replace(local)
        return True

    def exists(self, key: str) -> bool:
        return self.container.get_blob_client(key).exists()

    def size(self, key: str) -> int | None:
        from azure.core.exceptions import ResourceNotFoundError
        try:
            return self.container.get_blob_client(key).get_blob_properties().size
        except ResourceNotFoundError:
            return None

    def list(self, prefix: str) -> list[str]:
        return [b.name for b in self.container.list_blobs(name_starts_with=prefix)]

    def delete(self, key: str) -> None:
        self.container.delete_blob(key)

    def describe(self) -> str:
        return self._label
