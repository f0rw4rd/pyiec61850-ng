#!/usr/bin/env python3
"""
Tests for pyiec61850.mms.files module - MMS file services.

All tests use mocks since the C library isn't available in dev.
"""

import logging
import unittest
from unittest.mock import Mock, patch

logging.disable(logging.CRITICAL)


class TestFilesImports(unittest.TestCase):
    """Test files module imports."""

    def test_import_file_client(self):
        from pyiec61850.mms.files import FileClient

        self.assertIsNotNone(FileClient)

    def test_import_types(self):
        from pyiec61850.mms.files import FileInfo

        self.assertIsNotNone(FileInfo)

    def test_import_exceptions(self):
        from pyiec61850.mms.exceptions import MMSError
        from pyiec61850.mms.files import FileError, FileNotFoundError

        self.assertTrue(issubclass(FileError, MMSError))
        self.assertTrue(issubclass(FileNotFoundError, FileError))


class TestFileInfo(unittest.TestCase):
    """Test FileInfo dataclass."""

    def test_default_creation(self):
        from pyiec61850.mms.files import FileInfo

        info = FileInfo()
        self.assertEqual(info.name, "")
        self.assertEqual(info.size, 0)

    def test_with_values(self):
        from pyiec61850.mms.files import FileInfo

        info = FileInfo(name="test.log", size=1024, last_modified=1704067200000)
        self.assertEqual(info.name, "test.log")
        self.assertEqual(info.size, 1024)
        self.assertIsNotNone(info.last_modified_datetime)

    def test_to_dict(self):
        from pyiec61850.mms.files import FileInfo

        info = FileInfo(name="test.log", size=1024)
        d = info.to_dict()
        self.assertEqual(d["name"], "test.log")
        self.assertEqual(d["size"], 1024)


class TestFileClient(unittest.TestCase):
    """Test FileClient class."""

    def _make_mock_mms_client(self):
        client = Mock()
        client.is_connected = True
        client._connection = Mock()
        return client

    def test_raises_without_library(self):
        with patch("pyiec61850._libload.have_library", return_value=False):
            from pyiec61850.mms.exceptions import LibraryNotFoundError
            from pyiec61850.mms.files import FileClient

            with self.assertRaises(LibraryNotFoundError):
                FileClient(Mock())

    def test_creation_success(self):
        with patch("pyiec61850.mms.files._HAS_IEC61850", True):
            with patch("pyiec61850.mms.files.iec61850"):
                from pyiec61850.mms.files import FileClient

                client = self._make_mock_mms_client()
                fc = FileClient(client)
                self.assertIsNotNone(fc)

    def test_list_files_not_connected(self):
        with patch("pyiec61850.mms.files._HAS_IEC61850", True):
            with patch("pyiec61850.mms.files.iec61850"):
                from pyiec61850.mms.exceptions import NotConnectedError
                from pyiec61850.mms.files import FileClient

                client = Mock()
                client.is_connected = False
                fc = FileClient(client)
                with self.assertRaises(NotConnectedError):
                    fc.list_files("/")

    def test_list_files_empty(self):
        with patch("pyiec61850.mms.files._HAS_IEC61850", True):
            with patch("pyiec61850.mms.files.iec61850") as mock_iec:
                mock_iec.IED_ERROR_OK = 0
                mock_iec.IedConnection_getFileDirectory.return_value = (None, 0)

                from pyiec61850.mms.files import FileClient

                client = self._make_mock_mms_client()
                fc = FileClient(client)
                files = fc.list_files("/")
                self.assertEqual(files, [])

    def test_list_files_with_entries(self):
        with patch("pyiec61850.mms.files._HAS_IEC61850", True):
            with patch("pyiec61850.mms.files.iec61850") as mock_iec:
                mock_iec.IED_ERROR_OK = 0
                mock_list = Mock()
                mock_iec.IedConnection_getFileDirectory.return_value = (mock_list, 0)

                # Mock LinkedList with one entry
                mock_elem = Mock()
                mock_data = Mock()
                mock_iec.LinkedList_getNext.side_effect = [mock_elem, None]
                mock_iec.LinkedList_getData.return_value = mock_data
                mock_iec.FileDirectoryEntry_getFileName.return_value = "test.log"
                mock_iec.FileDirectoryEntry_getFileSize.return_value = 512
                mock_iec.FileDirectoryEntry_getLastModified.return_value = 0

                from pyiec61850.mms.files import FileClient

                client = self._make_mock_mms_client()
                fc = FileClient(client)
                files = fc.list_files("/")

                self.assertEqual(len(files), 1)
                self.assertEqual(files[0].name, "test.log")
                self.assertEqual(files[0].size, 512)

    def test_list_files_error(self):
        with patch("pyiec61850.mms.files._HAS_IEC61850", True):
            with patch("pyiec61850.mms.files.iec61850") as mock_iec:
                mock_iec.IED_ERROR_OK = 0
                mock_iec.IedConnection_getFileDirectory.return_value = (None, 5)

                from pyiec61850.mms.files import FileClient, FileError

                client = self._make_mock_mms_client()
                fc = FileClient(client)
                with self.assertRaises(FileError):
                    fc.list_files("/")

    def test_delete_file_success(self):
        with patch("pyiec61850.mms.files._HAS_IEC61850", True):
            with patch("pyiec61850.mms.files.iec61850") as mock_iec:
                mock_iec.IED_ERROR_OK = 0
                mock_iec.IedConnection_deleteFile.return_value = 0

                from pyiec61850.mms.files import FileClient

                client = self._make_mock_mms_client()
                fc = FileClient(client)
                result = fc.delete_file("test.log")
                self.assertTrue(result)

    def test_delete_file_error(self):
        with patch("pyiec61850.mms.files._HAS_IEC61850", True):
            with patch("pyiec61850.mms.files.iec61850") as mock_iec:
                mock_iec.IED_ERROR_OK = 0
                mock_iec.IedConnection_deleteFile.return_value = 3

                from pyiec61850.mms.files import FileClient, FileError

                client = self._make_mock_mms_client()
                fc = FileClient(client)
                with self.assertRaises(FileError):
                    fc.delete_file("test.log")

    def test_rename_file_success(self):
        # rename now routes through the real MMS layer (MmsConnection_fileRename)
        # since IedConnection_renameFile does not exist in the binding.
        with patch("pyiec61850.mms.files._HAS_IEC61850", True):
            with patch("pyiec61850.mms.files.iec61850") as mock_iec:
                mock_iec.MmsError_getValue.return_value = 0

                from pyiec61850.mms.files import FileClient

                client = self._make_mock_mms_client()
                fc = FileClient(client)
                result = fc.rename_file("old.log", "new.log")
                self.assertTrue(result)
                mock_iec.MmsConnection_fileRename.assert_called_once()

    def test_rename_file_error(self):
        with patch("pyiec61850.mms.files._HAS_IEC61850", True):
            with patch("pyiec61850.mms.files.iec61850") as mock_iec:
                mock_iec.MmsError_getValue.return_value = 3  # non-zero MMS error

                from pyiec61850.mms.files import FileClient, FileError

                client = self._make_mock_mms_client()
                fc = FileClient(client)
                with self.assertRaises(FileError):
                    fc.rename_file("old.log", "new.log")

    def test_delete_file_not_connected(self):
        with patch("pyiec61850.mms.files._HAS_IEC61850", True):
            with patch("pyiec61850.mms.files.iec61850"):
                from pyiec61850.mms.exceptions import NotConnectedError
                from pyiec61850.mms.files import FileClient

                client = Mock()
                client.is_connected = False
                fc = FileClient(client)
                with self.assertRaises(NotConnectedError):
                    fc.delete_file("test.log")

    def test_context_manager(self):
        with patch("pyiec61850.mms.files._HAS_IEC61850", True):
            with patch("pyiec61850.mms.files.iec61850"):
                from pyiec61850.mms.files import FileClient

                client = self._make_mock_mms_client()
                with FileClient(client) as fc:
                    self.assertIsNotNone(fc)


class TestFileClientCrashPaths(unittest.TestCase):
    """Test FileClient crash paths: NULL returns, download, rename."""

    def _make_mock_mms_client(self):
        client = Mock()
        client.is_connected = True
        client._connection = Mock()
        return client

    def test_list_files_null_data_skipped(self):
        """list_files must skip entries with NULL data."""
        with patch("pyiec61850.mms.files._HAS_IEC61850", True):
            with patch("pyiec61850.mms.files.iec61850") as mock_iec:
                mock_iec.IED_ERROR_OK = 0
                mock_list = Mock()
                mock_iec.IedConnection_getFileDirectory.return_value = (mock_list, 0)

                mock_elem1 = Mock()
                mock_elem2 = Mock()
                mock_iec.LinkedList_getNext.side_effect = [mock_elem1, mock_elem2, None]
                # First entry has NULL data, second has valid data
                mock_iec.LinkedList_getData.side_effect = [None, Mock()]
                mock_iec.FileDirectoryEntry_getFileName.return_value = "valid.log"
                mock_iec.FileDirectoryEntry_getFileSize.return_value = 100
                mock_iec.FileDirectoryEntry_getLastModified.return_value = 0

                from pyiec61850.mms.files import FileClient

                client = self._make_mock_mms_client()
                fc = FileClient(client)
                files = fc.list_files("/")

                self.assertEqual(len(files), 1)
                self.assertEqual(files[0].name, "valid.log")

    def test_list_files_non_tuple_result(self):
        """list_files with non-tuple result (direct return) must work."""
        with patch("pyiec61850.mms.files._HAS_IEC61850", True):
            with patch("pyiec61850.mms.files.iec61850") as mock_iec:
                mock_iec.IED_ERROR_OK = 0
                # Direct return (not tuple)
                mock_iec.IedConnection_getFileDirectory.return_value = None

                from pyiec61850.mms.files import FileClient

                client = self._make_mock_mms_client()
                fc = FileClient(client)
                files = fc.list_files("/")
                self.assertEqual(files, [])

    def test_list_files_deep_free_exception(self):
        """If the deep free throws, list_files must still return results.

        Updated for the list_files leak fix: the wrapper now deep-frees each
        FileDirectoryEntry (FileDirectoryEntry_destroy) and then frees the node
        structure with LinkedList_destroyStatic, instead of the shallow
        LinkedList_destroy that leaked every entry's fileName.
        """
        with patch("pyiec61850.mms.files._HAS_IEC61850", True):
            with patch("pyiec61850.mms.files.iec61850") as mock_iec:
                mock_iec.IED_ERROR_OK = 0
                mock_list = Mock()
                mock_iec.IedConnection_getFileDirectory.return_value = (mock_list, 0)
                mock_elem = Mock()
                mock_iec.LinkedList_getNext.side_effect = [mock_elem, None]
                mock_iec.LinkedList_getData.return_value = Mock()
                mock_iec.FileDirectoryEntry_getFileName.return_value = "test.log"
                mock_iec.FileDirectoryEntry_getFileSize.return_value = 50
                mock_iec.FileDirectoryEntry_getLastModified.return_value = 0
                mock_iec.FileDirectoryEntry_destroy.side_effect = RuntimeError("destroy failed")

                from pyiec61850.mms.files import FileClient

                client = self._make_mock_mms_client()
                fc = FileClient(client)
                files = fc.list_files("/")
                self.assertEqual(len(files), 1)

    def test_list_files_deep_frees_entries(self):
        """list_files must FileDirectoryEntry_destroy each entry then destroyStatic the list."""
        with patch("pyiec61850.mms.files._HAS_IEC61850", True):
            with patch("pyiec61850.mms.files.iec61850") as mock_iec:
                mock_iec.IED_ERROR_OK = 0
                mock_list = Mock()
                mock_iec.IedConnection_getFileDirectory.return_value = (mock_list, 0)
                mock_elem = Mock()
                mock_data = Mock()
                mock_iec.LinkedList_getNext.side_effect = [mock_elem, None]
                mock_iec.LinkedList_getData.return_value = mock_data
                mock_iec.FileDirectoryEntry_getFileName.return_value = "test.log"
                mock_iec.FileDirectoryEntry_getFileSize.return_value = 50
                mock_iec.FileDirectoryEntry_getLastModified.return_value = 0

                from pyiec61850.mms.files import FileClient

                client = self._make_mock_mms_client()
                fc = FileClient(client)
                fc.list_files("/")

                mock_iec.FileDirectoryEntry_destroy.assert_called_once_with(mock_data)
                mock_iec.LinkedList_destroyStatic.assert_called_once_with(mock_list)
                # The shallow LinkedList_destroy must NOT be used (it leaks entries).
                mock_iec.LinkedList_destroy.assert_not_called()

    def test_download_file_null_mms_connection(self):
        """download_file with NULL MMS connection must raise FileError."""
        with patch("pyiec61850.mms.files._HAS_IEC61850", True):
            with patch("pyiec61850.mms.files.iec61850") as mock_iec:
                mock_iec.IedConnection_getMmsConnection.return_value = None

                from pyiec61850.mms.files import FileClient, FileError

                client = self._make_mock_mms_client()
                fc = FileClient(client)
                with self.assertRaises(FileError):
                    fc.download_file("test.log")

    def test_download_file_failure_raises(self):
        """download_file: MmsConnection_downloadFile returning False must raise FileError.

        Updated for the download_file rewrite: the wrapper now uses the C helper
        MmsConnection_downloadFile (open/read/close in C) instead of the wrong-arity
        MmsConnection_fileOpen/fileClose calls that always raised TypeError.
        """
        with patch("pyiec61850.mms.files._HAS_IEC61850", True):
            with patch("pyiec61850.mms.files.iec61850") as mock_iec:
                mock_iec.IedConnection_getMmsConnection.return_value = Mock()
                mock_iec.MmsError_create.return_value = Mock()
                mock_iec.MmsConnection_downloadFile.return_value = False

                from pyiec61850.mms.files import FileClient, FileError

                client = self._make_mock_mms_client()
                fc = FileClient(client)
                with self.assertRaises(FileError):
                    fc.download_file("nonexistent.log")

    def test_download_file_success_returns_bytes(self):
        """download_file: on success returns the downloaded file's bytes.

        The C helper writes the file at the local path the wrapper passes in and
        returns True; the fake side_effect emulates that so we can assert the
        wrapper reads the bytes back.
        """
        with patch("pyiec61850.mms.files._HAS_IEC61850", True):
            with patch("pyiec61850.mms.files.iec61850") as mock_iec:
                mock_iec.IedConnection_getMmsConnection.return_value = Mock()
                mock_iec.MmsError_create.return_value = Mock()

                def fake_download(mms_conn, err, remote, local):
                    with open(local, "wb") as fh:
                        fh.write(b"hello-world")
                    return True

                mock_iec.MmsConnection_downloadFile.side_effect = fake_download

                from pyiec61850.mms.files import FileClient

                client = self._make_mock_mms_client()
                fc = FileClient(client)
                data = fc.download_file("test.log")

                self.assertEqual(data, b"hello-world")

    def test_download_file_exceeds_max_size(self):
        """download_file: a file larger than max_size must raise FileError."""
        with patch("pyiec61850.mms.files._HAS_IEC61850", True):
            with patch("pyiec61850.mms.files.iec61850") as mock_iec:
                mock_iec.IedConnection_getMmsConnection.return_value = Mock()
                mock_iec.MmsError_create.return_value = Mock()

                def fake_download(mms_conn, err, remote, local):
                    with open(local, "wb") as fh:
                        fh.write(b"0123456789")
                    return True

                mock_iec.MmsConnection_downloadFile.side_effect = fake_download

                from pyiec61850.mms.files import FileClient, FileError

                client = self._make_mock_mms_client()
                fc = FileClient(client)
                with self.assertRaises(FileError):
                    fc.download_file("test.log", max_size=5)

    def test_download_file_no_api_available(self):
        """download_file without MmsConnection_downloadFile must raise FileError."""
        with patch("pyiec61850.mms.files._HAS_IEC61850", True):
            with patch("pyiec61850.mms.files.iec61850") as mock_iec:
                mock_iec.IedConnection_getMmsConnection.return_value = Mock()
                del mock_iec.MmsConnection_downloadFile

                from pyiec61850.mms.files import FileClient, FileError

                client = self._make_mock_mms_client()
                fc = FileClient(client)
                with self.assertRaises(FileError):
                    fc.download_file("test.log")

    def test_delete_file_tuple_error(self):
        """delete_file with tuple error return must be handled."""
        with patch("pyiec61850.mms.files._HAS_IEC61850", True):
            with patch("pyiec61850.mms.files.iec61850") as mock_iec:
                mock_iec.IED_ERROR_OK = 0
                mock_iec.IedConnection_deleteFile.return_value = (0,)

                from pyiec61850.mms.files import FileClient

                client = self._make_mock_mms_client()
                fc = FileClient(client)
                result = fc.delete_file("test.log")
                self.assertTrue(result)

    def test_rename_file_no_api_available(self):
        """rename_file without IedConnection_renameFile must raise FileError."""
        with patch("pyiec61850.mms.files._HAS_IEC61850", True):
            with patch("pyiec61850.mms.files.iec61850") as mock_iec:
                mock_iec.IED_ERROR_OK = 0
                del mock_iec.IedConnection_renameFile

                from pyiec61850.mms.files import FileClient, FileError

                client = self._make_mock_mms_client()
                fc = FileClient(client)
                with self.assertRaises(FileError):
                    fc.rename_file("old.log", "new.log")

    def test_rename_file_tuple_error(self):
        """rename_file with tuple error return."""
        with patch("pyiec61850.mms.files._HAS_IEC61850", True):
            with patch("pyiec61850.mms.files.iec61850") as mock_iec:
                mock_iec.IED_ERROR_OK = 0
                mock_iec.IedConnection_renameFile.return_value = (5,)

                from pyiec61850.mms.files import FileClient, FileError

                client = self._make_mock_mms_client()
                fc = FileClient(client)
                with self.assertRaises(FileError):
                    fc.rename_file("old.log", "new.log")


if __name__ == "__main__":
    unittest.main()
