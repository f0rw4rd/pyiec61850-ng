#!/usr/bin/env python3
"""
MMS File Services Client

High-level wrapper for IEC 61850 MMS file services using
libiec61850 IedConnection file APIs.

Example:
    from pyiec61850.mms import MMSClient
    from pyiec61850.mms.files import FileClient

    with MMSClient() as mms:
        mms.connect("192.168.1.100", 102)
        files = FileClient(mms)

        # List files
        for f in files.list_files("/"):
            print(f"{f.name} ({f.size} bytes)")

        # Delete a file
        files.delete_file("/logs/old.log")
"""

import logging
import os
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

try:
    import pyiec61850.pyiec61850 as iec61850

    _HAS_IEC61850 = True
except ImportError:
    _HAS_IEC61850 = False
    iec61850 = None

from .._libload import require_library
from .exceptions import (
    LibraryNotFoundError,
    MMSError,
    NotConnectedError,
)
from .utils import safe_mms_error_destroy

logger = logging.getLogger(__name__)


class FileError(MMSError):
    """Error during file operations."""

    def __init__(self, message: str = "File error"):
        super().__init__(message)


class FileNotFoundError(FileError):
    """Requested file was not found."""

    def __init__(self, filename: str = ""):
        message = "File not found"
        if filename:
            message = f"File '{filename}' not found"
        super().__init__(message)
        self.filename = filename


class FileAccessError(FileError):
    """Access denied for file operation."""

    def __init__(self, filename: str = "", reason: str = ""):
        message = "File access error"
        if filename:
            message = f"Cannot access file '{filename}'"
        if reason:
            message += f": {reason}"
        super().__init__(message)
        self.filename = filename


@dataclass
class FileInfo:
    """Information about a file on the server."""

    name: str = ""
    size: int = 0
    last_modified: int = 0

    @property
    def last_modified_datetime(self) -> Optional[datetime]:
        """Return last_modified as datetime object."""
        if self.last_modified:
            try:
                return datetime.fromtimestamp(self.last_modified / 1000.0, tz=timezone.utc)
            except (ValueError, OSError):
                return None
        return None

    def to_dict(self) -> Dict[str, Any]:
        result = {
            "name": self.name,
            "size": self.size,
        }
        dt = self.last_modified_datetime
        if dt:
            result["last_modified"] = dt.isoformat()
        return result


class FileClient:
    """
    High-level MMS file services client.

    Provides file operations (list, download, upload, delete, rename)
    for an existing MMS connection.

    Example:
        file_client = FileClient(mms_client)
        entries = file_client.list_files("/")
        file_client.delete_file("/old_log.txt")
    """

    DEFAULT_MAX_DOWNLOAD_SIZE = 10 * 1024 * 1024  # 10 MB

    def __init__(self, mms_client):
        """
        Initialize file client.

        Args:
            mms_client: Connected MMSClient instance

        Raises:
            LibraryNotFoundError: If pyiec61850 is not available
        """
        require_library(LibraryNotFoundError)

        self._mms_client = mms_client

    def _get_connection(self):
        """Get the underlying IedConnection."""
        if not self._mms_client.is_connected:
            raise NotConnectedError()
        return self._mms_client._connection

    def list_files(self, directory: str = "") -> List[FileInfo]:
        """
        List files in a directory on the server.

        Args:
            directory: Directory path (empty string for root)

        Returns:
            List of FileInfo objects

        Raises:
            NotConnectedError: If not connected
            FileError: If directory listing fails
        """
        conn = self._get_connection()
        file_list = None
        entry_data = []

        try:
            result = iec61850.IedConnection_getFileDirectory(conn, directory)

            if isinstance(result, tuple):
                file_list, error = result[0], result[-1]
                if error != iec61850.IED_ERROR_OK:
                    raise FileError(f"Failed to list directory '{directory}': error {error}")
            else:
                file_list = result

            files = []
            if file_list:
                element = iec61850.LinkedList_getNext(file_list)
                while element:
                    data = iec61850.LinkedList_getData(element)
                    if data:
                        # Remember each entry's data so it can be deep-freed below;
                        # extract all fields BEFORE anything is destroyed.
                        entry_data.append(data)
                        info = FileInfo()
                        try:
                            info.name = iec61850.FileDirectoryEntry_getFileName(data)
                        except Exception as e:
                            logger.debug("reading file directory entry name: %s", e)
                        try:
                            info.size = iec61850.FileDirectoryEntry_getFileSize(data)
                        except Exception as e:
                            logger.debug("reading file directory entry size: %s", e)
                        try:
                            info.last_modified = iec61850.FileDirectoryEntry_getLastModified(data)
                        except Exception as e:
                            logger.debug("reading file directory entry last-modified: %s", e)
                        files.append(info)
                    element = iec61850.LinkedList_getNext(element)

            return files

        except NotConnectedError:
            raise
        except FileError:
            raise
        except Exception as e:
            raise FileError(f"Failed to list directory '{directory}': {e}")
        finally:
            # Each FileDirectoryEntry owns its fileName string; a plain
            # LinkedList_destroy frees only the nodes and leaks every entry.
            # Destroy each entry's data with FileDirectoryEntry_destroy, then
            # free the node structure with LinkedList_destroyStatic (nodes only).
            if file_list:
                try:
                    for data in entry_data:
                        iec61850.FileDirectoryEntry_destroy(data)
                    iec61850.LinkedList_destroyStatic(file_list)
                except Exception as e:
                    logger.debug("destroying file list: %s", e)

    def download_file(
        self,
        filename: str,
        max_size: int = DEFAULT_MAX_DOWNLOAD_SIZE,
        local_path: Optional[str] = None,
    ) -> bytes:
        """
        Download a file from the server.

        Uses the C helper MmsConnection_downloadFile, which performs the whole
        open/read/close sequence in C (the raw MmsConnection_fileRead needs a C
        callback that cannot be built from Python) and writes to a local path.

        Args:
            filename: Name of the file to download
            max_size: Maximum file size in bytes (safety limit)
            local_path: Optional local destination path. When omitted, the file
                is downloaded to a temporary file which is removed before return.

        Returns:
            File contents as bytes

        Raises:
            NotConnectedError: If not connected
            FileNotFoundError: If file does not exist
            FileError: If download fails
        """
        conn = self._get_connection()

        mms_conn = iec61850.IedConnection_getMmsConnection(conn)
        if not mms_conn:
            raise FileError("Cannot get MMS connection for file download")

        if not hasattr(iec61850, "MmsConnection_downloadFile"):
            raise FileError("MMS file download API not available in SWIG bindings")

        # Use a caller-supplied destination, or a temp file we clean up ourselves.
        use_tempfile = local_path is None
        if use_tempfile:
            tmp = tempfile.NamedTemporaryFile(prefix="pyiec61850_dl_", delete=False)
            local_path = tmp.name
            tmp.close()

        mms_error = iec61850.MmsError_create()
        try:
            result = iec61850.MmsConnection_downloadFile(mms_conn, mms_error, filename, local_path)
            if isinstance(result, tuple):
                result = result[0]

            if not result:
                raise FileError(f"Failed to download '{filename}'")

            try:
                size = os.path.getsize(local_path)
            except OSError as e:
                raise FileError(f"Failed to download '{filename}': {e}")

            if size > max_size:
                raise FileError(f"File '{filename}' size {size} exceeds max_size {max_size}")

            with open(local_path, "rb") as f:
                data = f.read()

            logger.info(f"Downloaded '{filename}' ({len(data)} bytes)")
            return data

        except NotConnectedError:
            raise
        except (FileNotFoundError, FileError):
            raise
        except Exception as e:
            raise FileError(f"Failed to download '{filename}': {e}")
        finally:
            safe_mms_error_destroy(mms_error)
            if use_tempfile:
                try:
                    os.unlink(local_path)
                except OSError:
                    pass

    def delete_file(self, filename: str) -> bool:
        """
        Delete a file from the server.

        Args:
            filename: Name of file to delete

        Returns:
            True if deleted successfully

        Raises:
            NotConnectedError: If not connected
            FileError: If deletion fails
        """
        conn = self._get_connection()

        try:
            error = iec61850.IedConnection_deleteFile(conn, filename)

            if isinstance(error, tuple):
                error = error[-1]

            if error != iec61850.IED_ERROR_OK:
                raise FileError(f"Failed to delete '{filename}': error {error}")

            logger.info(f"Deleted file '{filename}'")
            return True

        except NotConnectedError:
            raise
        except FileError:
            raise
        except Exception as e:
            raise FileError(f"Failed to delete '{filename}': {e}")

    def rename_file(self, old_name: str, new_name: str) -> bool:
        """
        Rename a file on the server.

        Args:
            old_name: Current file name
            new_name: New file name

        Returns:
            True if renamed successfully

        Raises:
            NotConnectedError: If not connected
            FileError: If rename fails
        """
        conn = self._get_connection()

        # There is no IedConnection_renameFile in libiec61850; rename is only
        # exposed at the MMS layer as MmsConnection_fileRename. The old
        # hasattr(IedConnection_renameFile) guard was always False, so
        # rename_file never worked on any wheel.
        mms_conn = iec61850.IedConnection_getMmsConnection(conn)
        if not mms_conn:
            raise FileError("IedConnection has no MmsConnection")

        mms_error = iec61850.MmsError_create()
        try:
            iec61850.MmsConnection_fileRename(mms_conn, mms_error, old_name, new_name)
            code = iec61850.MmsError_getValue(mms_error)
            if code != 0:
                raise FileError(
                    f"Failed to rename '{old_name}' to '{new_name}': "
                    f"MMS error {iec61850.MmsError_toString(code)}"
                )
            logger.info(f"Renamed '{old_name}' to '{new_name}'")
            return True

        except NotConnectedError:
            raise
        except FileError:
            raise
        except Exception as e:
            raise FileError(f"Failed to rename '{old_name}': {e}")
        finally:
            safe_mms_error_destroy(mms_error)

    def __enter__(self) -> "FileClient":
        """Context manager entry."""
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> bool:
        """Context manager exit."""
        return False
