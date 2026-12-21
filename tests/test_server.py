#!/usr/bin/env python3
"""
Tests for pyiec61850.server module - IEC 61850 server.

All tests use mocks since the C library isn't available in dev.
"""

import logging
import unittest
from unittest.mock import Mock, patch

logging.disable(logging.CRITICAL)


class TestServerImports(unittest.TestCase):
    """Test server module imports."""

    def test_import_module(self):
        from pyiec61850 import server

        self.assertIsNotNone(server)

    def test_import_server(self):
        from pyiec61850.server import IedServer

        self.assertIsNotNone(IedServer)

    def test_import_types(self):
        from pyiec61850.server import ServerConfig

        self.assertIsNotNone(ServerConfig)

    def test_import_exceptions(self):
        from pyiec61850.server import (
            ModelError,
            ServerError,
            UpdateError,
        )

        self.assertTrue(issubclass(ModelError, ServerError))
        self.assertTrue(issubclass(UpdateError, ServerError))

    def test_import_constants(self):
        from pyiec61850.server import (
            CHECK_OK,
            CONTROL_ACCEPTED,
            CONTROL_RESULT_FAILED,
            CONTROL_RESULT_OK,
        )

        # Control-handler results (ControlHandlerResult): accept == OK == 1.
        self.assertEqual(CONTROL_RESULT_OK, 1)
        self.assertEqual(CONTROL_RESULT_FAILED, 0)
        # Check-handler accept (CheckHandlerResult) is -1, not 0.
        self.assertEqual(CONTROL_ACCEPTED, -1)
        self.assertEqual(CHECK_OK, -1)


class TestServerConfig(unittest.TestCase):
    """Test ServerConfig dataclass."""

    def test_default_values(self):
        from pyiec61850.server import ServerConfig

        cfg = ServerConfig()
        self.assertEqual(cfg.port, 102)
        self.assertEqual(cfg.max_connections, 5)
        self.assertFalse(cfg.enable_goose_publishing)

    def test_custom_values(self):
        from pyiec61850.server import ServerConfig

        cfg = ServerConfig(port=8102, max_connections=20, enable_goose_publishing=True)
        self.assertEqual(cfg.port, 8102)
        self.assertEqual(cfg.max_connections, 20)
        self.assertTrue(cfg.enable_goose_publishing)

    def test_to_dict(self):
        from pyiec61850.server import ServerConfig

        cfg = ServerConfig(port=102)
        d = cfg.to_dict()
        self.assertEqual(d["port"], 102)
        self.assertIn("max_connections", d)


class TestIedServer(unittest.TestCase):
    """Test IedServer class."""

    def test_raises_without_library(self):
        with patch("pyiec61850._libload.have_library", return_value=False):
            from pyiec61850.server import IedServer, LibraryNotFoundError

            with self.assertRaises(LibraryNotFoundError):
                IedServer()

    def test_creation_without_model(self):
        with patch("pyiec61850.server.server._HAS_IEC61850", True):
            with patch("pyiec61850.server.server.iec61850"):
                from pyiec61850.server import IedServer

                srv = IedServer()
                self.assertFalse(srv.is_running)
                self.assertEqual(srv.port, 102)

    def test_creation_with_model(self):
        with patch("pyiec61850.server.server._HAS_IEC61850", True):
            with patch("pyiec61850.server.server.iec61850") as mock_iec:
                mock_model = Mock()
                # _load_model prefers the ...Ex variant (the only model loader
                # callable from Python with a str path).
                mock_iec.ConfigFileParser_createModelFromConfigFileEx.return_value = mock_model

                from pyiec61850.server import IedServer

                srv = IedServer("model.cfg")
                self.assertEqual(srv._model, mock_model)

    def test_creation_with_bad_model(self):
        with patch("pyiec61850.server.server._HAS_IEC61850", True):
            with patch("pyiec61850.server.server.iec61850") as mock_iec:
                mock_iec.ConfigFileParser_createModelFromConfigFileEx.return_value = None

                from pyiec61850.server import IedServer, ModelError

                with self.assertRaises(ModelError):
                    IedServer("bad_model.cfg")

    def test_start_success(self):
        with patch("pyiec61850.server.server._HAS_IEC61850", True):
            with patch("pyiec61850.server.server.iec61850") as mock_iec:
                mock_model = Mock()
                mock_iec.ConfigFileParser_createModelFromConfigFileEx.return_value = mock_model
                mock_server = Mock()
                # start() now always applies the IedServerConfig via
                # createWithConfig (tls may be None). The typemap permits a NULL
                # TLSConfiguration there, so no TLS is required.
                mock_iec.IedServer_createWithConfig.return_value = mock_server
                mock_iec.IedServer_isRunning.return_value = True

                from pyiec61850.server import IedServer

                srv = IedServer("model.cfg")
                srv.start(8102)

                self.assertTrue(srv.is_running)
                self.assertEqual(srv.port, 8102)
                mock_iec.IedServer_start.assert_called_once_with(mock_server, 8102)
                # config is passed with tls=None (default ServerConfig)
                self.assertIsNone(mock_iec.IedServer_createWithConfig.call_args[0][1])

    def test_start_already_running(self):
        with patch("pyiec61850.server.server._HAS_IEC61850", True):
            with patch("pyiec61850.server.server.iec61850") as mock_iec:
                mock_iec.IedModel_createFromConfigFile.return_value = Mock()
                mock_iec.IedServer_create.return_value = Mock()
                mock_iec.IedServer_isRunning.return_value = True

                from pyiec61850.server import AlreadyRunningError, IedServer

                srv = IedServer("model.cfg")
                srv.start()
                with self.assertRaises(AlreadyRunningError):
                    srv.start()

    def test_start_no_model(self):
        with patch("pyiec61850.server.server._HAS_IEC61850", True):
            with patch("pyiec61850.server.server.iec61850"):
                from pyiec61850.server import IedServer, ModelError

                srv = IedServer()
                with self.assertRaises(ModelError):
                    srv.start()

    def test_start_failed(self):
        with patch("pyiec61850.server.server._HAS_IEC61850", True):
            with patch("pyiec61850.server.server.iec61850") as mock_iec:
                mock_iec.IedModel_createFromConfigFile.return_value = Mock()
                mock_iec.IedServer_create.return_value = Mock()
                mock_iec.IedServer_isRunning.return_value = False

                from pyiec61850.server import IedServer, ServerError

                srv = IedServer("model.cfg")
                with self.assertRaises(ServerError):
                    srv.start()

    def test_stop(self):
        with patch("pyiec61850.server.server._HAS_IEC61850", True):
            with patch("pyiec61850.server.server.iec61850") as mock_iec:
                mock_iec.IedModel_createFromConfigFile.return_value = Mock()
                mock_server = Mock()
                mock_iec.IedServer_create.return_value = mock_server
                mock_iec.IedServer_isRunning.return_value = True

                from pyiec61850.server import IedServer

                srv = IedServer("model.cfg")
                srv.start()
                srv.stop()

                self.assertFalse(srv.is_running)
                mock_iec.IedServer_stop.assert_called_once()
                mock_iec.IedServer_destroy.assert_called_once()

    def test_stop_when_not_running(self):
        with patch("pyiec61850.server.server._HAS_IEC61850", True):
            with patch("pyiec61850.server.server.iec61850"):
                from pyiec61850.server import IedServer

                srv = IedServer()
                srv.stop()  # Should not raise

    def test_update_boolean(self):
        with patch("pyiec61850.server.server._HAS_IEC61850", True):
            with patch("pyiec61850.server.server.iec61850") as mock_iec:
                mock_iec.IedModel_createFromConfigFile.return_value = Mock()
                mock_iec.IedServer_create.return_value = Mock()
                mock_iec.IedServer_isRunning.return_value = True
                mock_node = Mock()
                mock_iec.IedModel_getModelNodeByObjectReference.return_value = mock_node

                from pyiec61850.server import IedServer

                srv = IedServer("model.cfg")
                srv.start()
                srv.update_boolean("myLD/GGIO1.Ind1.stVal", True)

                mock_iec.IedServer_updateBooleanAttributeValue.assert_called_once()

    def test_update_boolean_not_running(self):
        with patch("pyiec61850.server.server._HAS_IEC61850", True):
            with patch("pyiec61850.server.server.iec61850"):
                from pyiec61850.server import IedServer, NotRunningError

                srv = IedServer()
                with self.assertRaises(NotRunningError):
                    srv.update_boolean("test", True)

    def test_update_boolean_node_not_found(self):
        with patch("pyiec61850.server.server._HAS_IEC61850", True):
            with patch("pyiec61850.server.server.iec61850") as mock_iec:
                mock_iec.IedModel_createFromConfigFile.return_value = Mock()
                mock_iec.IedServer_create.return_value = Mock()
                mock_iec.IedServer_isRunning.return_value = True
                mock_iec.IedModel_getModelNodeByObjectReference.return_value = None

                from pyiec61850.server import IedServer, UpdateError

                srv = IedServer("model.cfg")
                srv.start()
                with self.assertRaises(UpdateError):
                    srv.update_boolean("nonexistent", True)

    def test_update_float(self):
        with patch("pyiec61850.server.server._HAS_IEC61850", True):
            with patch("pyiec61850.server.server.iec61850") as mock_iec:
                mock_iec.IedModel_createFromConfigFile.return_value = Mock()
                mock_iec.IedServer_create.return_value = Mock()
                mock_iec.IedServer_isRunning.return_value = True
                mock_iec.IedModel_getModelNodeByObjectReference.return_value = Mock()

                from pyiec61850.server import IedServer

                srv = IedServer("model.cfg")
                srv.start()
                srv.update_float("myLD/MMXU1.TotW.mag.f", 1234.5)

                mock_iec.IedServer_updateFloatAttributeValue.assert_called_once()

    def test_update_int32(self):
        with patch("pyiec61850.server.server._HAS_IEC61850", True):
            with patch("pyiec61850.server.server.iec61850") as mock_iec:
                mock_iec.IedModel_createFromConfigFile.return_value = Mock()
                mock_iec.IedServer_create.return_value = Mock()
                mock_iec.IedServer_isRunning.return_value = True
                mock_iec.IedModel_getModelNodeByObjectReference.return_value = Mock()

                from pyiec61850.server import IedServer

                srv = IedServer("model.cfg")
                srv.start()
                srv.update_int32("myLD/GGIO1.SPCSO1.stVal", 42)

                mock_iec.IedServer_updateInt32AttributeValue.assert_called_once()

    def test_context_manager(self):
        with patch("pyiec61850.server.server._HAS_IEC61850", True):
            with patch("pyiec61850.server.server.iec61850") as mock_iec:
                mock_iec.IedModel_createFromConfigFile.return_value = Mock()
                mock_iec.IedServer_create.return_value = Mock()
                mock_iec.IedServer_isRunning.return_value = True

                from pyiec61850.server import IedServer

                with IedServer("model.cfg") as srv:
                    srv.start()
                    self.assertTrue(srv.is_running)

                self.assertFalse(srv.is_running)
                mock_iec.IedServer_stop.assert_called()

    def test_lock_unlock_data_model(self):
        with patch("pyiec61850.server.server._HAS_IEC61850", True):
            with patch("pyiec61850.server.server.iec61850") as mock_iec:
                mock_iec.IedModel_createFromConfigFile.return_value = Mock()
                mock_server = Mock()
                mock_iec.IedServer_create.return_value = mock_server
                mock_iec.IedServer_isRunning.return_value = True

                from pyiec61850.server import IedServer

                srv = IedServer("model.cfg")
                srv.start()
                srv.lock_data_model()
                srv.unlock_data_model()

                mock_iec.IedServer_lockDataModel.assert_called_once()
                mock_iec.IedServer_unlockDataModel.assert_called_once()


class TestIedServerCrashPaths(unittest.TestCase):
    """Test IedServer crash paths: start/stop, cleanup ordering, model loading."""

    def test_load_model_fallback_api(self):
        """_load_model must fall back to ConfigFileParser if IedModel not available."""
        with patch("pyiec61850.server.server._HAS_IEC61850", True):
            with patch("pyiec61850.server.server.iec61850") as mock_iec:
                del mock_iec.IedModel_createFromConfigFile
                mock_iec.ConfigFileParser_createModelFromConfigFile.return_value = Mock()

                from pyiec61850.server import IedServer

                srv = IedServer("model.cfg")
                self.assertIsNotNone(srv._model)

    def test_load_model_no_api_available(self):
        """_load_model with no loading API must raise ModelError."""
        with patch("pyiec61850.server.server._HAS_IEC61850", True):
            with patch("pyiec61850.server.server.iec61850") as mock_iec:
                del mock_iec.ConfigFileParser_createModelFromConfigFileEx
                del mock_iec.IedModel_createFromConfigFile

                from pyiec61850.server import IedServer, ModelError

                with self.assertRaises(ModelError):
                    IedServer("model.cfg")

    def test_load_model_exception_wraps(self):
        """_load_model must wrap unexpected exceptions in ModelError."""
        with patch("pyiec61850.server.server._HAS_IEC61850", True):
            with patch("pyiec61850.server.server.iec61850") as mock_iec:
                mock_iec.ConfigFileParser_createModelFromConfigFileEx.side_effect = RuntimeError(
                    "disk fail"
                )

                from pyiec61850.server import IedServer, ModelError

                with self.assertRaises(ModelError):
                    IedServer("model.cfg")

    def test_start_server_create_null(self):
        """IedServer_create returning NULL must raise ServerError."""
        with patch("pyiec61850.server.server._HAS_IEC61850", True):
            with patch("pyiec61850.server.server.iec61850") as mock_iec:
                mock_iec.IedModel_createFromConfigFile.return_value = Mock()
                # Remove config API so it falls through to IedServer_create
                del mock_iec.IedServerConfig_create
                mock_iec.IedServer_create.return_value = None

                from pyiec61850.server import IedServer, ServerError

                srv = IedServer("model.cfg")
                with self.assertRaises(ServerError):
                    srv.start()

    def test_start_unexpected_exception_triggers_cleanup(self):
        """Unexpected exception during start must trigger _cleanup."""
        with patch("pyiec61850.server.server._HAS_IEC61850", True):
            with patch("pyiec61850.server.server.iec61850") as mock_iec:
                mock_iec.IedModel_createFromConfigFile.return_value = Mock()
                mock_iec.IedServer_createWithConfig.return_value = Mock()
                mock_iec.IedServer_start.side_effect = RuntimeError("bind failed")

                from pyiec61850.server import IedServer, ServerError

                srv = IedServer("model.cfg")
                with self.assertRaises(ServerError):
                    srv.start()

                self.assertIsNone(srv._server)

    def test_start_with_goose_publishing(self):
        """start() with enable_goose_publishing must call enableGoosePublishing."""
        with patch("pyiec61850.server.server._HAS_IEC61850", True):
            with patch("pyiec61850.server.server.iec61850") as mock_iec:
                mock_iec.IedModel_createFromConfigFile.return_value = Mock()
                mock_iec.IedServer_createWithConfig.return_value = Mock()
                mock_iec.IedServer_isRunning.return_value = True

                from pyiec61850.server import IedServer, ServerConfig

                cfg = ServerConfig(enable_goose_publishing=True)
                srv = IedServer("model.cfg", config=cfg)
                srv.start()

                mock_iec.IedServer_enableGoosePublishing.assert_called()

    def test_start_goose_publishing_failure_no_crash(self):
        """If enableGoosePublishing fails, start() must continue."""
        with patch("pyiec61850.server.server._HAS_IEC61850", True):
            with patch("pyiec61850.server.server.iec61850") as mock_iec:
                mock_iec.IedModel_createFromConfigFile.return_value = Mock()
                mock_iec.IedServer_createWithConfig.return_value = Mock()
                mock_iec.IedServer_isRunning.return_value = True
                mock_iec.IedServer_enableGoosePublishing.side_effect = RuntimeError("fail")

                from pyiec61850.server import IedServer, ServerConfig

                cfg = ServerConfig(enable_goose_publishing=True)
                srv = IedServer("model.cfg", config=cfg)
                srv.start()  # Must not raise

                self.assertTrue(srv.is_running)

    def test_cleanup_destroy_exception_still_clears(self):
        """If IedServer_destroy throws, references must still be cleared."""
        with patch("pyiec61850.server.server._HAS_IEC61850", True):
            with patch("pyiec61850.server.server.iec61850") as mock_iec:
                mock_iec.IedServer_destroy.side_effect = RuntimeError("destroy failed")

                from pyiec61850.server import IedServer

                srv = IedServer()
                srv._running = True
                srv._server = Mock()
                srv._model = Mock()

                srv.stop()  # Must not raise

                self.assertIsNone(srv._server)
                self.assertIsNone(srv._model)
                self.assertFalse(srv.is_running)

    def test_cleanup_config_destroy_exception_no_crash(self):
        """If IedServerConfig_destroy throws, cleanup must continue."""
        with patch("pyiec61850.server.server._HAS_IEC61850", True):
            with patch("pyiec61850.server.server.iec61850") as mock_iec:
                mock_iec.IedServerConfig_destroy.side_effect = RuntimeError("fail")

                from pyiec61850.server import IedServer

                srv = IedServer()
                srv._running = True
                srv._server = Mock()
                srv._ied_server_config = Mock()
                srv._model = Mock()

                srv.stop()  # Must not raise

                self.assertIsNone(srv._ied_server_config)

    def test_stop_server_stop_exception_still_cleans_up(self):
        """If IedServer_stop throws, cleanup must still happen."""
        with patch("pyiec61850.server.server._HAS_IEC61850", True):
            with patch("pyiec61850.server.server.iec61850") as mock_iec:
                mock_iec.IedServer_stop.side_effect = RuntimeError("stop failed")

                from pyiec61850.server import IedServer

                srv = IedServer()
                srv._running = True
                srv._server = Mock()
                srv._model = Mock()

                srv.stop()  # Must not raise

                self.assertFalse(srv.is_running)
                mock_iec.IedServer_destroy.assert_called_once()

    def test_double_stop_no_crash(self):
        """Calling stop() twice must not crash."""
        with patch("pyiec61850.server.server._HAS_IEC61850", True):
            with patch("pyiec61850.server.server.iec61850") as mock_iec:
                mock_iec.IedModel_createFromConfigFile.return_value = Mock()
                mock_iec.IedServer_createWithConfig.return_value = Mock()
                mock_iec.IedServer_isRunning.return_value = True

                from pyiec61850.server import IedServer

                srv = IedServer("model.cfg")
                srv.start()
                srv.stop()
                srv.stop()  # Must be no-op
                self.assertFalse(srv.is_running)

    def test_update_visible_string(self):
        """update_visible_string must call the correct C function."""
        with patch("pyiec61850.server.server._HAS_IEC61850", True):
            with patch("pyiec61850.server.server.iec61850") as mock_iec:
                mock_iec.IedModel_createFromConfigFile.return_value = Mock()
                mock_iec.IedServer_createWithConfig.return_value = Mock()
                mock_iec.IedServer_isRunning.return_value = True
                mock_iec.IedModel_getModelNodeByObjectReference.return_value = Mock()

                from pyiec61850.server import IedServer

                srv = IedServer("model.cfg")
                srv.start()
                srv.update_visible_string("myLD/LLN0.NamPlt.vendor", "test")

                mock_iec.IedServer_updateVisibleStringAttributeValue.assert_called_once()

    def test_update_quality(self):
        """update_quality must call the correct C function."""
        with patch("pyiec61850.server.server._HAS_IEC61850", True):
            with patch("pyiec61850.server.server.iec61850") as mock_iec:
                mock_iec.IedModel_createFromConfigFile.return_value = Mock()
                mock_iec.IedServer_createWithConfig.return_value = Mock()
                mock_iec.IedServer_isRunning.return_value = True
                mock_iec.IedModel_getModelNodeByObjectReference.return_value = Mock()

                from pyiec61850.server import IedServer

                srv = IedServer("model.cfg")
                srv.start()
                srv.update_quality("myLD/MMXU1.TotW.q", 0)

                mock_iec.IedServer_updateQuality.assert_called_once()

    def test_update_timestamp(self):
        """update_timestamp must call the correct C function."""
        with patch("pyiec61850.server.server._HAS_IEC61850", True):
            with patch("pyiec61850.server.server.iec61850") as mock_iec:
                mock_iec.IedModel_createFromConfigFile.return_value = Mock()
                mock_iec.IedServer_createWithConfig.return_value = Mock()
                mock_iec.IedServer_isRunning.return_value = True
                mock_iec.IedModel_getModelNodeByObjectReference.return_value = Mock()

                from pyiec61850.server import IedServer

                srv = IedServer("model.cfg")
                srv.start()
                srv.update_timestamp("myLD/MMXU1.TotW.t", 1704067200000)

                mock_iec.IedServer_updateUTCTimeAttributeValue.assert_called_once()

    def test_update_functions_node_not_found(self):
        """All update functions must raise UpdateError when node not found."""
        with patch("pyiec61850.server.server._HAS_IEC61850", True):
            with patch("pyiec61850.server.server.iec61850") as mock_iec:
                mock_iec.IedModel_createFromConfigFile.return_value = Mock()
                mock_iec.IedServer_createWithConfig.return_value = Mock()
                mock_iec.IedServer_isRunning.return_value = True
                mock_iec.IedModel_getModelNodeByObjectReference.return_value = None

                from pyiec61850.server import IedServer, UpdateError

                srv = IedServer("model.cfg")
                srv.start()

                with self.assertRaises(UpdateError):
                    srv.update_visible_string("bad", "val")
                with self.assertRaises(UpdateError):
                    srv.update_quality("bad", 0)
                with self.assertRaises(UpdateError):
                    srv.update_timestamp("bad", 0)

    def test_set_control_handler_not_running(self):
        """set_control_handler when not running must raise NotRunningError."""
        with patch("pyiec61850.server.server._HAS_IEC61850", True):
            with patch("pyiec61850.server.server.iec61850"):
                from pyiec61850.server import IedServer, NotRunningError

                srv = IedServer()
                with self.assertRaises(NotRunningError):
                    srv.set_control_handler("test", Mock())

    def test_set_control_handler_not_callable(self):
        """set_control_handler with non-callable must raise ControlHandlerError."""
        with patch("pyiec61850.server.server._HAS_IEC61850", True):
            with patch("pyiec61850.server.server.iec61850") as mock_iec:
                mock_iec.IedModel_createFromConfigFile.return_value = Mock()
                mock_iec.IedServer_createWithConfig.return_value = Mock()
                mock_iec.IedServer_isRunning.return_value = True

                from pyiec61850.server import ControlHandlerError, IedServer

                srv = IedServer("model.cfg")
                srv.start()
                with self.assertRaises(ControlHandlerError):
                    srv.set_control_handler("test", "not_callable")

    def test_set_control_handler_node_not_found(self):
        """set_control_handler with missing node must raise ControlHandlerError."""
        with patch("pyiec61850.server.server._HAS_IEC61850", True):
            with patch("pyiec61850.server.server.iec61850") as mock_iec:
                mock_iec.IedModel_createFromConfigFile.return_value = Mock()
                mock_iec.IedServer_createWithConfig.return_value = Mock()
                mock_iec.IedServer_isRunning.return_value = True
                mock_iec.IedModel_getModelNodeByObjectReference.return_value = None

                from pyiec61850.server import ControlHandlerError, IedServer

                srv = IedServer("model.cfg")
                srv.start()
                with self.assertRaises(ControlHandlerError):
                    srv.set_control_handler("nonexistent", Mock())

    def test_enable_goose_publishing_not_running(self):
        """enable_goose_publishing when not running must raise NotRunningError."""
        with patch("pyiec61850.server.server._HAS_IEC61850", True):
            with patch("pyiec61850.server.server.iec61850"):
                from pyiec61850.server import IedServer, NotRunningError

                srv = IedServer()
                with self.assertRaises(NotRunningError):
                    srv.enable_goose_publishing()

    def test_disable_goose_publishing_not_running(self):
        """disable_goose_publishing when not running must raise NotRunningError."""
        with patch("pyiec61850.server.server._HAS_IEC61850", True):
            with patch("pyiec61850.server.server.iec61850"):
                from pyiec61850.server import IedServer, NotRunningError

                srv = IedServer()
                with self.assertRaises(NotRunningError):
                    srv.disable_goose_publishing()

    def test_get_number_of_open_connections_not_running(self):
        """get_number_of_open_connections when not running must raise NotRunningError."""
        with patch("pyiec61850.server.server._HAS_IEC61850", True):
            with patch("pyiec61850.server.server.iec61850"):
                from pyiec61850.server import IedServer, NotRunningError

                srv = IedServer()
                with self.assertRaises(NotRunningError):
                    srv.get_number_of_open_connections()

    def test_get_number_of_open_connections_exception_raises(self):
        """A native failure must raise ServerError, not be masked as 0 clients."""
        with patch("pyiec61850.server.server._HAS_IEC61850", True):
            with patch("pyiec61850.server.server.iec61850") as mock_iec:
                mock_iec.IedModel_createFromConfigFile.return_value = Mock()
                mock_iec.IedServer_createWithConfig.return_value = Mock()
                mock_iec.IedServer_isRunning.return_value = True
                mock_iec.IedServer_getNumberOfOpenConnections.side_effect = RuntimeError("fail")

                from pyiec61850.server import IedServer, ServerError

                srv = IedServer("model.cfg")
                srv.start()
                with self.assertRaises(ServerError):
                    srv.get_number_of_open_connections()


class TestConnectionRecordParsing(unittest.TestCase):
    """Test parsing of the native connection-tracking record strings."""

    def test_parse_connection_record(self):
        from pyiec61850.server.server import _parse_connection_record

        info = _parse_connection_record("3;1700000000000;10.0.0.5:53412;10.0.0.1:102")
        self.assertIsNotNone(info)
        self.assertEqual(info.conn_id, 3)
        self.assertEqual(info.peer_address, "10.0.0.5:53412")
        self.assertEqual(info.local_address, "10.0.0.1:102")
        self.assertEqual(int(info.connected_at.timestamp() * 1000), 1700000000000)
        self.assertIsNotNone(info.connected_at.tzinfo)

    def test_parse_connection_record_ipv6(self):
        """IPv6 addresses contain colons; the record separator is ';'."""
        from pyiec61850.server.server import _parse_connection_record

        info = _parse_connection_record("1;1700000000000;::1:53412;::1:102")
        self.assertIsNotNone(info)
        self.assertEqual(info.peer_address, "::1:53412")
        self.assertEqual(info.local_address, "::1:102")

    def test_parse_connection_record_invalid(self):
        from pyiec61850.server.server import _parse_connection_record

        self.assertIsNone(_parse_connection_record(None))
        self.assertIsNone(_parse_connection_record(""))
        self.assertIsNone(_parse_connection_record("1;2;only-three"))
        self.assertIsNone(_parse_connection_record("x;1700000000000;peer;local"))
        self.assertIsNone(_parse_connection_record("1;not-a-time;peer;local"))

    def test_parse_connection_event(self):
        from pyiec61850.server.server import _parse_connection_event
        from pyiec61850.server.types import ConnectionEventKind

        ev = _parse_connection_event("7;1;1700000000000;10.0.0.5:53412")
        self.assertIsNotNone(ev)
        self.assertEqual(ev.conn_id, 7)
        self.assertEqual(ev.kind, ConnectionEventKind.CONNECTED)
        self.assertEqual(ev.peer_address, "10.0.0.5:53412")

        ev = _parse_connection_event("7;0;1700000005000;10.0.0.5:53412")
        self.assertEqual(ev.kind, ConnectionEventKind.DISCONNECTED)

    def test_parse_connection_event_invalid(self):
        from pyiec61850.server.server import _parse_connection_event

        self.assertIsNone(_parse_connection_event(None))
        self.assertIsNone(_parse_connection_event(""))
        self.assertIsNone(_parse_connection_event("7;1;123"))
        self.assertIsNone(_parse_connection_event("7;x;123;peer"))


class TestConnectionTypes(unittest.TestCase):
    """Test ConnectionInfo / ConnectionEvent dataclasses."""

    def test_connection_info_duration(self):
        from datetime import datetime, timedelta, timezone

        from pyiec61850.server import ConnectionInfo

        info = ConnectionInfo()
        self.assertIsNone(info.duration)

        info = ConnectionInfo(
            conn_id=1,
            connected_at=datetime.now(timezone.utc) - timedelta(seconds=10),
        )
        self.assertGreaterEqual(info.duration.total_seconds(), 10)

    def test_connection_info_to_dict(self):
        from datetime import datetime, timezone

        from pyiec61850.server import ConnectionInfo

        info = ConnectionInfo(
            conn_id=2,
            peer_address="10.0.0.5:53412",
            local_address="10.0.0.1:102",
            connected_at=datetime.now(timezone.utc),
        )
        d = info.to_dict()
        self.assertEqual(d["conn_id"], 2)
        self.assertEqual(d["peer_address"], "10.0.0.5:53412")
        self.assertIsNotNone(d["connected_at"])
        self.assertGreaterEqual(d["duration_seconds"], 0)

        d = ConnectionInfo().to_dict()
        self.assertIsNone(d["connected_at"])
        self.assertIsNone(d["duration_seconds"])

    def test_connection_event_to_dict(self):
        from datetime import datetime, timezone

        from pyiec61850.server import ConnectionEvent, ConnectionEventKind

        ev = ConnectionEvent(
            conn_id=5,
            kind=ConnectionEventKind.DISCONNECTED,
            timestamp=datetime.now(timezone.utc),
            peer_address="10.0.0.5:53412",
        )
        d = ev.to_dict()
        self.assertEqual(d["kind"], "disconnected")
        self.assertEqual(d["conn_id"], 5)
        self.assertIsNotNone(d["timestamp"])


class TestConnectionTracking(unittest.TestCase):
    """Test IedServer connection-tracking API (mocked bindings)."""

    @staticmethod
    def _neutralize(srv):
        # Drop native/mock handles so a GC-delayed __del__ cannot fire
        # IedServer_destroy into a later test's mock (mock-held cycles keep
        # these objects alive past the test method).
        srv._running = False
        srv._server = None
        srv._model = None
        srv._tracking_installed = False

    def _started_server(self, mock_iec, tracking=True, max_events=256):
        from pyiec61850.server import IedServer

        mock_iec.ConfigFileParser_createModelFromConfigFileEx.return_value = Mock()
        mock_iec.IedServer_create.return_value = Mock()
        mock_iec.IedServer_isRunning.return_value = True
        mock_iec.IedServer_connectionTrackingEnable.return_value = True
        mock_iec.IedServer_connectionTrackingDisable.return_value = True

        srv = IedServer("model.cfg")
        if tracking:
            srv.enable_connection_tracking(max_events=max_events)
        srv.start(8102)
        self.addCleanup(self._neutralize, srv)
        return srv

    def test_enable_before_start_installs_tracker(self):
        with patch("pyiec61850.server.server._HAS_IEC61850", True):
            with patch("pyiec61850.server.server.iec61850") as mock_iec:
                srv = self._started_server(mock_iec, max_events=64)

                mock_iec.IedServer_connectionTrackingEnable.assert_called_once_with(srv._server, 64)

    def test_enable_while_running_raises(self):
        with patch("pyiec61850.server.server._HAS_IEC61850", True):
            with patch("pyiec61850.server.server.iec61850") as mock_iec:
                from pyiec61850.server import AlreadyRunningError

                srv = self._started_server(mock_iec, tracking=False)
                with self.assertRaises(AlreadyRunningError):
                    srv.enable_connection_tracking()

    def test_enable_negative_max_events_raises(self):
        with patch("pyiec61850.server.server._HAS_IEC61850", True):
            with patch("pyiec61850.server.server.iec61850"):
                from pyiec61850.server import IedServer

                srv = IedServer()
                with self.assertRaises(ValueError):
                    srv.enable_connection_tracking(max_events=-1)

    def test_start_fails_when_binding_lacks_tracking(self):
        """Old wheels without the tracking symbols must fail start() clearly."""
        with patch("pyiec61850.server.server._HAS_IEC61850", True):
            with patch("pyiec61850.server.server.iec61850") as mock_iec:
                from pyiec61850.server import IedServer, ServerError

                mock_iec.ConfigFileParser_createModelFromConfigFileEx.return_value = Mock()
                mock_iec.IedServer_create.return_value = Mock()
                mock_iec.IedServer_isRunning.return_value = True
                del mock_iec.IedServer_connectionTrackingEnable

                srv = IedServer("model.cfg")
                srv.enable_connection_tracking()
                with self.assertRaises(ServerError):
                    srv.start(8102)

    def test_start_fails_when_native_enable_fails(self):
        with patch("pyiec61850.server.server._HAS_IEC61850", True):
            with patch("pyiec61850.server.server.iec61850") as mock_iec:
                from pyiec61850.server import IedServer, ServerError

                mock_iec.ConfigFileParser_createModelFromConfigFileEx.return_value = Mock()
                mock_iec.IedServer_create.return_value = Mock()
                mock_iec.IedServer_isRunning.return_value = True
                mock_iec.IedServer_connectionTrackingEnable.return_value = False

                srv = IedServer("model.cfg")
                srv.enable_connection_tracking()
                with self.assertRaises(ServerError):
                    srv.start(8102)

    def test_get_connections(self):
        with patch("pyiec61850.server.server._HAS_IEC61850", True):
            with patch("pyiec61850.server.server.iec61850") as mock_iec:
                srv = self._started_server(mock_iec)

                mock_iec.IedServer_connectionTrackingCount.return_value = 2
                mock_iec.IedServer_connectionTrackingGetEntry.side_effect = [
                    "1;1700000000000;10.0.0.5:53412;10.0.0.1:102",
                    "2;1700000001000;10.0.0.6:40000;10.0.0.1:102",
                ]

                conns = srv.get_connections()
                self.assertEqual(len(conns), 2)
                self.assertEqual(conns[0].conn_id, 1)
                self.assertEqual(conns[1].peer_address, "10.0.0.6:40000")

    def test_get_connections_skips_stale_index(self):
        """A NULL record (connection gone between count and get) is skipped."""
        with patch("pyiec61850.server.server._HAS_IEC61850", True):
            with patch("pyiec61850.server.server.iec61850") as mock_iec:
                srv = self._started_server(mock_iec)

                mock_iec.IedServer_connectionTrackingCount.return_value = 2
                mock_iec.IedServer_connectionTrackingGetEntry.side_effect = [
                    "1;1700000000000;10.0.0.5:53412;10.0.0.1:102",
                    None,
                ]

                conns = srv.get_connections()
                self.assertEqual(len(conns), 1)

    def test_get_connections_tracking_off_count(self):
        """Native count of -1 (tracking not enabled) yields an empty list."""
        with patch("pyiec61850.server.server._HAS_IEC61850", True):
            with patch("pyiec61850.server.server.iec61850") as mock_iec:
                srv = self._started_server(mock_iec)

                mock_iec.IedServer_connectionTrackingCount.return_value = -1
                self.assertEqual(srv.get_connections(), [])

    def test_get_connections_not_running(self):
        with patch("pyiec61850.server.server._HAS_IEC61850", True):
            with patch("pyiec61850.server.server.iec61850"):
                from pyiec61850.server import IedServer, NotRunningError

                srv = IedServer()
                srv.enable_connection_tracking()
                with self.assertRaises(NotRunningError):
                    srv.get_connections()

    def test_get_connections_without_tracking_raises(self):
        with patch("pyiec61850.server.server._HAS_IEC61850", True):
            with patch("pyiec61850.server.server.iec61850") as mock_iec:
                from pyiec61850.server import ServerError

                srv = self._started_server(mock_iec, tracking=False)
                with self.assertRaises(ServerError):
                    srv.get_connections()

    def test_poll_connection_events(self):
        with patch("pyiec61850.server.server._HAS_IEC61850", True):
            with patch("pyiec61850.server.server.iec61850") as mock_iec:
                from pyiec61850.server import ConnectionEventKind

                srv = self._started_server(mock_iec)

                mock_iec.IedServer_connectionTrackingPopEvent.side_effect = [
                    "1;1;1700000000000;10.0.0.5:53412",
                    "1;0;1700000005000;10.0.0.5:53412",
                    None,
                ]

                events = srv.poll_connection_events()
                self.assertEqual(len(events), 2)
                self.assertEqual(events[0].kind, ConnectionEventKind.CONNECTED)
                self.assertEqual(events[1].kind, ConnectionEventKind.DISCONNECTED)
                self.assertEqual(events[1].conn_id, 1)

    def test_poll_connection_events_respects_limit(self):
        with patch("pyiec61850.server.server._HAS_IEC61850", True):
            with patch("pyiec61850.server.server.iec61850") as mock_iec:
                srv = self._started_server(mock_iec)

                mock_iec.IedServer_connectionTrackingPopEvent.side_effect = [
                    "1;1;1700000000000;peer1",
                    "2;1;1700000001000;peer2",
                ]

                events = srv.poll_connection_events(max_events=1)
                self.assertEqual(len(events), 1)
                self.assertEqual(mock_iec.IedServer_connectionTrackingPopEvent.call_count, 1)

    def test_stop_disables_tracking_before_destroy(self):
        with patch("pyiec61850.server.server._HAS_IEC61850", True):
            with patch("pyiec61850.server.server.iec61850") as mock_iec:
                srv = self._started_server(mock_iec)
                server_handle = srv._server

                srv.stop()

                mock_iec.IedServer_connectionTrackingDisable.assert_called_once_with(server_handle)
                mock_iec.IedServer_destroy.assert_called_once_with(server_handle)
                self.assertFalse(srv._tracking_installed)

    def test_stop_without_tracking_never_calls_disable(self):
        with patch("pyiec61850.server.server._HAS_IEC61850", True):
            with patch("pyiec61850.server.server.iec61850") as mock_iec:
                srv = self._started_server(mock_iec, tracking=False)
                srv.stop()
                mock_iec.IedServer_connectionTrackingDisable.assert_not_called()


if __name__ == "__main__":
    unittest.main()
