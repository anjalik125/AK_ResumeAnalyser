"""
Azure Blob Storage Reader
==========================
Downloads resumes from Azure Blob Storage for processing.
Supports incremental sync — only downloads new/modified files since last run.
Sync state stored in PostgreSQL (NOT on local disk).
Downloads go to a temp directory, processed, then cleaned up.
"""

import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Dict, Optional
from loguru import logger

from config.settings import settings


class BlobStorageReader:
    """
    Reads resumes from Azure Blob Storage.
    Features:
    - Incremental sync (only new/modified files)
    - Sync state tracked in PostgreSQL (not local disk)
    - Downloads to temp dir for processing, then cleaned up
    - Supports PDF, DOCX, DOC, TXT
    """

    SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".doc", ".txt"}

    def __init__(self):
        from azure.storage.blob import BlobServiceClient
        self.blob_service = BlobServiceClient.from_connection_string(
            settings.AZURE_STORAGE_CONNECTION_STRING
        )
        self.container_client = self.blob_service.get_container_client(
            settings.AZURE_BLOB_CONTAINER
        )
        # Use temp dir for downloads (cleaned up after processing)
        self._temp_dir = os.path.join(tempfile.gettempdir(), "resume_analyser_poc")
        os.makedirs(self._temp_dir, exist_ok=True)
        logger.info(
            f"BlobStorageReader connected to container '{settings.AZURE_BLOB_CONTAINER}' "
            f"on account '{self.blob_service.account_name}'"
        )

    # ── Public API ───────────────────────────────────────────────────

    def list_all_resumes(self) -> List[Dict]:
        """
        List every resume blob in the container.
        Returns metadata without downloading the files.
        """
        blobs = []
        for blob in self.container_client.list_blobs():
            ext = Path(blob.name).suffix.lower()
            if ext in self.SUPPORTED_EXTENSIONS:
                blobs.append({
                    "name": blob.name,
                    "size": blob.size,
                    "last_modified": blob.last_modified.isoformat(),
                    "content_type": blob.content_settings.content_type
                    if blob.content_settings else None,
                    "extension": ext,
                })
        logger.info(f"Found {len(blobs)} resume blobs in container")
        return blobs

    def download_all(self, target_dir: Optional[str] = None) -> List[str]:
        """
        Download ALL resumes from blob storage to temp directory.
        Use for initial full-index run.
        """
        target_dir = target_dir or self._temp_dir
        downloaded = []

        for blob in self.container_client.list_blobs():
            ext = Path(blob.name).suffix.lower()
            if ext not in self.SUPPORTED_EXTENSIONS:
                continue
            local_path = self._download_blob(blob.name, target_dir)
            if local_path:
                downloaded.append(local_path)

        logger.info(f"Downloaded {len(downloaded)} resumes to temp dir")
        # Save sync state to PostgreSQL
        self._save_sync_state(len(downloaded))
        return downloaded

    def download_new_and_modified(self, target_dir: Optional[str] = None) -> List[str]:
        """
        Download only resumes added/modified SINCE the last sync.
        Sync state read from PostgreSQL.
        """
        target_dir = target_dir or self._temp_dir
        last_sync = self._load_last_sync_time()
        downloaded = []

        for blob in self.container_client.list_blobs():
            ext = Path(blob.name).suffix.lower()
            if ext not in self.SUPPORTED_EXTENSIONS:
                continue

            # Only download if newer than last sync
            if last_sync and blob.last_modified <= last_sync:
                continue

            local_path = self._download_blob(blob.name, target_dir)
            if local_path:
                downloaded.append(local_path)

        logger.info(
            f"Incremental sync: {len(downloaded)} new/modified resumes "
            f"(since {last_sync or 'never'})"
        )
        self._save_sync_state(len(downloaded))
        return downloaded

    def download_single(self, blob_name: str, target_dir: Optional[str] = None) -> Optional[str]:
        """Download a single resume by blob name"""
        target_dir = target_dir or self._temp_dir
        return self._download_blob(blob_name, target_dir)

    def get_blob_count(self) -> int:
        """Get total number of resume blobs"""
        count = 0
        for blob in self.container_client.list_blobs():
            ext = Path(blob.name).suffix.lower()
            if ext in self.SUPPORTED_EXTENSIONS:
                count += 1
        return count

    # ── Private Helpers ──────────────────────────────────────────────

    def _download_blob(self, blob_name: str, target_dir: str) -> Optional[str]:
        """Download a single blob to a temp file"""
        try:
            local_path = os.path.join(target_dir, blob_name.replace("/", os.sep))
            os.makedirs(os.path.dirname(local_path), exist_ok=True)

            blob_client = self.container_client.get_blob_client(blob_name)
            with open(local_path, "wb") as f:
                stream = blob_client.download_blob()
                f.write(stream.readall())

            logger.debug(f"Downloaded: {blob_name} → {local_path}")
            return local_path
        except Exception as e:
            logger.error(f"Failed to download blob '{blob_name}': {e}")
            return None

    def _save_sync_state(self, files_synced: int):
        """Save sync state to PostgreSQL"""
        try:
            from indexing.postgres_store import get_postgres_store
            pg = get_postgres_store()
            pg.update_sync_time(source="blob_storage", files_synced=files_synced)
        except Exception as e:
            logger.warning(f"Could not save sync state to PostgreSQL: {e}")

    def _load_last_sync_time(self) -> Optional[datetime]:
        """Load last sync time from PostgreSQL"""
        try:
            from indexing.postgres_store import get_postgres_store
            pg = get_postgres_store()
            return pg.get_last_sync_time(source="blob_storage")
        except Exception as e:
            logger.warning(f"Could not load sync state from PostgreSQL: {e}")
            return None

    def cleanup_temp_files(self):
        """Clean up downloaded temp files after processing"""
        import shutil
        if os.path.exists(self._temp_dir):
            shutil.rmtree(self._temp_dir, ignore_errors=True)
            os.makedirs(self._temp_dir, exist_ok=True)
            logger.info("Temp files cleaned up")


# ── Convenience function ─────────────────────────────────────────────

_reader = None

def get_blob_reader() -> BlobStorageReader:
    """Singleton factory"""
    global _reader
    if _reader is None:
        _reader = BlobStorageReader()
    return _reader
