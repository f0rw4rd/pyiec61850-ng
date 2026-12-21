#!/usr/bin/env python3
"""
Tests for pyiec61850.mms.tls module - TLS configuration and connections.

All tests use mocks since the C library isn't available in dev.
"""

import logging
import unittest
from unittest.mock import Mock, patch

from .support import install_binding

logging.disable(logging.CRITICAL)

_TLS_MODULE = ["pyiec61850.mms.tls"]


class TestTLSImports(unittest.TestCase):
    """Test TLS module imports."""

    def test_import_tls_config(self):
        from pyiec61850.mms.tls import TLSConfig

        self.assertIsNotNone(TLSConfig)

    def test_import_functions(self):
        from pyiec61850.mms.tls import (
            create_tls_configuration,
            create_tls_connection,
            destroy_tls_configuration,
        )

        self.assertIsNotNone(create_tls_configuration)
        self.assertIsNotNone(destroy_tls_configuration)
        self.assertIsNotNone(create_tls_connection)

    def test_import_exceptions(self):
        from pyiec61850.mms.exceptions import MMSError
        from pyiec61850.mms.tls import TLSConfigError, TLSError

        self.assertTrue(issubclass(TLSError, MMSError))
        self.assertTrue(issubclass(TLSConfigError, TLSError))


class TestTLSConfig(unittest.TestCase):
    """Test TLSConfig dataclass."""

    def test_default_values(self):
        from pyiec61850.mms.tls import TLSConfig

        cfg = TLSConfig()
        self.assertEqual(cfg.own_cert, "")
        self.assertEqual(cfg.own_key, "")
        self.assertEqual(cfg.ca_certs, [])
        self.assertTrue(cfg.chain_validation)
        self.assertFalse(cfg.allow_only_known_certs)

    def test_custom_values(self):
        from pyiec61850.mms.tls import TLSConfig

        cfg = TLSConfig(
            own_cert="client.pem",
            own_key="client-key.pem",
            ca_certs=["ca.pem", "intermediate.pem"],
            chain_validation=False,
            allow_only_known_certs=True,
        )
        self.assertEqual(cfg.own_cert, "client.pem")
        self.assertEqual(cfg.own_key, "client-key.pem")
        self.assertEqual(len(cfg.ca_certs), 2)
        self.assertFalse(cfg.chain_validation)
        self.assertTrue(cfg.allow_only_known_certs)

    def test_to_dict(self):
        from pyiec61850.mms.tls import TLSConfig

        cfg = TLSConfig(own_cert="cert.pem", own_key="key.pem")
        d = cfg.to_dict()
        self.assertEqual(d["own_cert"], "cert.pem")
        self.assertEqual(d["own_key"], "key.pem")
        self.assertIn("chain_validation", d)
        self.assertIn("allow_only_known_certs", d)
        self.assertIn("ca_certs", d)

    def test_ca_certs_independent_instances(self):
        from pyiec61850.mms.tls import TLSConfig

        cfg1 = TLSConfig()
        cfg2 = TLSConfig()
        cfg1.ca_certs.append("test.pem")
        self.assertEqual(len(cfg2.ca_certs), 0)

    def test_time_validation_default_on(self):
        from pyiec61850.mms.tls import TLSConfig

        cfg = TLSConfig()
        self.assertTrue(cfg.time_validation)

    def test_to_dict_includes_new_fields(self):
        from pyiec61850.mms.tls import TLSConfig

        d = TLSConfig().to_dict()
        self.assertIn("time_validation", d)
        self.assertIn("insecure", d)

    def test_insecure_default_off(self):
        from pyiec61850.mms.tls import TLSConfig

        self.assertFalse(TLSConfig().insecure)

    def test_pinning_constructor(self):
        from pyiec61850.mms.tls import TLSConfig

        cfg = TLSConfig.pinning("server.pem", own_cert="c.pem", own_key="k.pem")
        self.assertEqual(cfg.allowed_certs, ["server.pem"])
        self.assertTrue(cfg.allow_only_known_certs)
        self.assertFalse(cfg.chain_validation)
        self.assertTrue(cfg.time_validation)
        self.assertEqual(cfg.own_cert, "c.pem")

    def test_pinning_allow_expired(self):
        from pyiec61850.mms.tls import TLSConfig

        cfg = TLSConfig.pinning("server.pem", allow_expired=True)
        self.assertFalse(cfg.time_validation)


class TestCreateTLSConfiguration(unittest.TestCase):
    """Test create_tls_configuration function."""

    def test_raises_without_library(self):
        with patch("pyiec61850._libload.have_library", return_value=False):
            from pyiec61850.mms.exceptions import LibraryNotFoundError
            from pyiec61850.mms.tls import TLSConfig, create_tls_configuration

            with self.assertRaises(LibraryNotFoundError):
                create_tls_configuration(TLSConfig(own_cert="cert.pem", own_key="key.pem"))

    def test_raises_without_tls_support(self):
        with patch("pyiec61850.mms.tls._HAS_IEC61850", True):
            mock_iec = Mock(spec=[])  # Empty spec = no attributes
            with patch("pyiec61850.mms.tls.iec61850", mock_iec):
                from pyiec61850.mms.tls import (
                    TLSConfig,
                    TLSError,
                    create_tls_configuration,
                )

                with self.assertRaises(TLSError):
                    create_tls_configuration(
                        TLSConfig(own_cert="cert.pem", own_key="key.pem", ca_certs=["ca.pem"])
                    )

    def test_raises_without_own_cert(self):
        with patch("pyiec61850.mms.tls._HAS_IEC61850", True):
            with patch("pyiec61850.mms.tls.iec61850") as mock_iec:
                mock_iec.TLSConfiguration_create = Mock()
                from pyiec61850.mms.tls import (
                    TLSConfig,
                    TLSConfigError,
                    create_tls_configuration,
                )

                with self.assertRaises(TLSConfigError):
                    create_tls_configuration(TLSConfig(own_key="key.pem"))

    def test_raises_without_own_key(self):
        with patch("pyiec61850.mms.tls._HAS_IEC61850", True):
            with patch("pyiec61850.mms.tls.iec61850") as mock_iec:
                mock_iec.TLSConfiguration_create = Mock()
                from pyiec61850.mms.tls import (
                    TLSConfig,
                    TLSConfigError,
                    create_tls_configuration,
                )

                with self.assertRaises(TLSConfigError):
                    create_tls_configuration(TLSConfig(own_cert="cert.pem"))

    def test_success(self):
        with patch("pyiec61850.mms.tls._HAS_IEC61850", True):
            with patch("pyiec61850.mms.tls.iec61850") as mock_iec:
                mock_tls = Mock()
                mock_iec.TLSConfiguration_create.return_value = mock_tls

                from pyiec61850.mms.tls import TLSConfig, create_tls_configuration

                config = TLSConfig(
                    own_cert="cert.pem",
                    own_key="key.pem",
                    ca_certs=["ca.pem"],
                )
                result = create_tls_configuration(config)

                self.assertEqual(result, mock_tls)
                mock_iec.TLSConfiguration_create.assert_called_once()
                mock_iec.TLSConfiguration_setOwnCertificateFromFile.assert_called_once_with(
                    mock_tls, "cert.pem"
                )
                mock_iec.TLSConfiguration_setOwnKeyFromFile.assert_called_once_with(
                    mock_tls, "key.pem", None
                )
                mock_iec.TLSConfiguration_addCACertificateFromFile.assert_called_once_with(
                    mock_tls, "ca.pem"
                )
                mock_iec.TLSConfiguration_setChainValidation.assert_called_once_with(mock_tls, True)
                mock_iec.TLSConfiguration_setAllowOnlyKnownCertificates.assert_called_once_with(
                    mock_tls, False
                )

    def test_success_multiple_ca_certs(self):
        with patch("pyiec61850.mms.tls._HAS_IEC61850", True):
            with patch("pyiec61850.mms.tls.iec61850") as mock_iec:
                mock_tls = Mock()
                mock_iec.TLSConfiguration_create.return_value = mock_tls

                from pyiec61850.mms.tls import TLSConfig, create_tls_configuration

                config = TLSConfig(
                    own_cert="cert.pem",
                    own_key="key.pem",
                    ca_certs=["ca1.pem", "ca2.pem", "ca3.pem"],
                )
                create_tls_configuration(config)

                self.assertEqual(mock_iec.TLSConfiguration_addCACertificateFromFile.call_count, 3)

    def test_create_returns_none_raises(self):
        with patch("pyiec61850.mms.tls._HAS_IEC61850", True):
            with patch("pyiec61850.mms.tls.iec61850") as mock_iec:
                mock_iec.TLSConfiguration_create.return_value = None

                from pyiec61850.mms.tls import (
                    TLSConfig,
                    TLSError,
                    create_tls_configuration,
                )

                with self.assertRaises(TLSError):
                    create_tls_configuration(
                        TLSConfig(own_cert="cert.pem", own_key="key.pem", ca_certs=["ca.pem"])
                    )

    def test_create_exception_wraps_in_tls_error(self):
        with patch("pyiec61850.mms.tls._HAS_IEC61850", True):
            with patch("pyiec61850.mms.tls.iec61850") as mock_iec:
                mock_iec.TLSConfiguration_create.side_effect = RuntimeError("boom")

                from pyiec61850.mms.tls import (
                    TLSConfig,
                    TLSError,
                    create_tls_configuration,
                )

                with self.assertRaises(TLSError):
                    create_tls_configuration(
                        TLSConfig(own_cert="cert.pem", own_key="key.pem", ca_certs=["ca.pem"])
                    )


class TestDestroyTLSConfiguration(unittest.TestCase):
    """Test destroy_tls_configuration function."""

    def test_destroy_none(self):
        from pyiec61850.mms.tls import destroy_tls_configuration

        # Should not raise
        destroy_tls_configuration(None)

    def test_destroy_success(self):
        with patch("pyiec61850.mms.tls._HAS_IEC61850", True):
            with patch("pyiec61850.mms.tls.iec61850") as mock_iec:
                from pyiec61850.mms.tls import destroy_tls_configuration

                mock_tls = Mock()
                destroy_tls_configuration(mock_tls)
                mock_iec.TLSConfiguration_destroy.assert_called_once_with(mock_tls)

    def test_destroy_no_library(self):
        with patch("pyiec61850.mms.tls._HAS_IEC61850", False):
            from pyiec61850.mms.tls import destroy_tls_configuration

            # Should not raise even without library
            destroy_tls_configuration(Mock())

    def test_destroy_exception_suppressed(self):
        with patch("pyiec61850.mms.tls._HAS_IEC61850", True):
            with patch("pyiec61850.mms.tls.iec61850") as mock_iec:
                mock_iec.TLSConfiguration_destroy.side_effect = RuntimeError("boom")
                from pyiec61850.mms.tls import destroy_tls_configuration

                # Should not raise - exceptions suppressed in cleanup
                destroy_tls_configuration(Mock())


class TestCreateTLSConnection(unittest.TestCase):
    """Test create_tls_connection function."""

    def test_raises_without_library(self):
        with patch("pyiec61850._libload.have_library", return_value=False):
            from pyiec61850.mms.exceptions import LibraryNotFoundError
            from pyiec61850.mms.tls import create_tls_connection

            with self.assertRaises(LibraryNotFoundError):
                create_tls_connection(Mock())

    def test_raises_without_tls_support(self):
        with patch("pyiec61850.mms.tls._HAS_IEC61850", True):
            mock_iec = Mock(spec=[])  # No attributes
            with patch("pyiec61850.mms.tls.iec61850", mock_iec):
                from pyiec61850.mms.tls import TLSError, create_tls_connection

                with self.assertRaises(TLSError):
                    create_tls_connection(Mock())

    def test_success(self):
        with patch("pyiec61850.mms.tls._HAS_IEC61850", True):
            with patch("pyiec61850.mms.tls.iec61850") as mock_iec:
                mock_conn = Mock()
                mock_iec.IedConnection_createWithTlsSupport.return_value = mock_conn

                from pyiec61850.mms.tls import create_tls_connection

                mock_tls = Mock()
                result = create_tls_connection(mock_tls)

                self.assertEqual(result, mock_conn)
                mock_iec.IedConnection_createWithTlsSupport.assert_called_once_with(mock_tls)

    def test_returns_none_raises(self):
        with patch("pyiec61850.mms.tls._HAS_IEC61850", True):
            with patch("pyiec61850.mms.tls.iec61850") as mock_iec:
                mock_iec.IedConnection_createWithTlsSupport.return_value = None

                from pyiec61850.mms.tls import TLSError, create_tls_connection

                with self.assertRaises(TLSError):
                    create_tls_connection(Mock())

    def test_exception_wraps_in_tls_error(self):
        with patch("pyiec61850.mms.tls._HAS_IEC61850", True):
            with patch("pyiec61850.mms.tls.iec61850") as mock_iec:
                mock_iec.IedConnection_createWithTlsSupport.side_effect = RuntimeError("boom")

                from pyiec61850.mms.tls import TLSError, create_tls_connection

                with self.assertRaises(TLSError):
                    create_tls_connection(Mock())


class TestTLSVersionEnum(unittest.TestCase):
    """TLSVersion values must match the tls_config.h TLSConfigVersion enum."""

    def test_values_match_header(self):
        from pyiec61850.mms.tls import TLSVersion

        self.assertEqual(TLSVersion.NOT_SELECTED, 0)
        self.assertEqual(TLSVersion.SSL_3_0, 3)
        self.assertEqual(TLSVersion.TLS_1_0, 4)
        self.assertEqual(TLSVersion.TLS_1_1, 5)
        self.assertEqual(TLSVersion.TLS_1_2, 6)
        self.assertEqual(TLSVersion.TLS_1_3, 7)


class TestCreateTLSConfigurationBehavior(unittest.TestCase):
    """New behavior: server-auth-only mode, bool-return checking, cleanup on
    failure, version pinning. Uses the faithful binding fake so phantom
    function names fail here rather than at runtime."""

    def _create(self, config):
        from pyiec61850.mms.tls import create_tls_configuration

        return create_tls_configuration(config)

    def test_server_auth_only_skips_own_cert(self):
        from pyiec61850.mms.tls import TLSConfig

        binding = install_binding(self, modules=_TLS_MODULE)
        result = self._create(TLSConfig(ca_certs=["ca.pem"]))

        self.assertEqual(result, binding.TLSConfiguration_create.return_value)
        binding.TLSConfiguration_setOwnCertificateFromFile.assert_not_called()
        binding.TLSConfiguration_setOwnKeyFromFile.assert_not_called()
        binding.TLSConfiguration_addCACertificateFromFile.assert_called_once_with(result, "ca.pem")

    def test_own_cert_failure_raises_and_destroys(self):
        from pyiec61850.mms.tls import TLSConfig, TLSConfigError

        binding = install_binding(self, modules=_TLS_MODULE)
        binding.TLSConfiguration_setOwnCertificateFromFile.return_value = False

        with self.assertRaises(TLSConfigError):
            self._create(TLSConfig(own_cert="bad.pem", own_key="key.pem", ca_certs=["ca.pem"]))
        binding.TLSConfiguration_destroy.assert_called_once_with(
            binding.TLSConfiguration_create.return_value
        )

    def test_own_key_failure_raises_and_destroys(self):
        from pyiec61850.mms.tls import TLSConfig, TLSConfigError

        binding = install_binding(self, modules=_TLS_MODULE)
        binding.TLSConfiguration_setOwnKeyFromFile.return_value = False

        with self.assertRaises(TLSConfigError):
            self._create(TLSConfig(own_cert="cert.pem", own_key="bad-key.pem", ca_certs=["ca.pem"]))
        binding.TLSConfiguration_destroy.assert_called_once()

    def test_ca_cert_failure_raises_and_destroys(self):
        from pyiec61850.mms.tls import TLSConfig, TLSConfigError

        binding = install_binding(self, modules=_TLS_MODULE)
        binding.TLSConfiguration_addCACertificateFromFile.return_value = False

        with self.assertRaises(TLSConfigError):
            self._create(TLSConfig(ca_certs=["bad-ca.pem"]))
        binding.TLSConfiguration_destroy.assert_called_once()

    def test_key_password_passed_through(self):
        from pyiec61850.mms.tls import TLSConfig

        binding = install_binding(self, modules=_TLS_MODULE)
        result = self._create(
            TLSConfig(
                own_cert="cert.pem",
                own_key="key.pem",
                key_password="secret",
                ca_certs=["ca.pem"],
            )
        )
        binding.TLSConfiguration_setOwnKeyFromFile.assert_called_once_with(
            result, "key.pem", "secret"
        )

    def test_allowed_certs_added(self):
        from pyiec61850.mms.tls import TLSConfig

        binding = install_binding(self, modules=_TLS_MODULE)
        result = self._create(
            TLSConfig(
                allowed_certs=["peer1.pem", "peer2.pem"],
                allow_only_known_certs=True,
                chain_validation=False,
            )
        )
        self.assertEqual(binding.TLSConfiguration_addAllowedCertificateFromFile.call_count, 2)
        binding.TLSConfiguration_setAllowOnlyKnownCertificates.assert_called_once_with(result, True)

    def test_allowed_cert_failure_raises_and_destroys(self):
        from pyiec61850.mms.tls import TLSConfig, TLSConfigError

        binding = install_binding(self, modules=_TLS_MODULE)
        binding.TLSConfiguration_addAllowedCertificateFromFile.return_value = False

        with self.assertRaises(TLSConfigError):
            self._create(
                TLSConfig(
                    allowed_certs=["bad.pem"],
                    allow_only_known_certs=True,
                    chain_validation=False,
                )
            )
        binding.TLSConfiguration_destroy.assert_called_once()

    def test_min_max_versions_applied(self):
        from pyiec61850.mms.tls import TLSConfig, TLSVersion

        binding = install_binding(self, modules=_TLS_MODULE)
        result = self._create(
            TLSConfig(
                ca_certs=["ca.pem"],
                min_version=TLSVersion.TLS_1_2,
                max_version=TLSVersion.TLS_1_3,
            )
        )
        binding.TLSConfiguration_setMinTlsVersion.assert_called_once_with(result, 6)
        binding.TLSConfiguration_setMaxTlsVersion.assert_called_once_with(result, 7)

    def test_versions_not_applied_by_default(self):
        from pyiec61850.mms.tls import TLSConfig

        binding = install_binding(self, modules=_TLS_MODULE)
        self._create(TLSConfig(ca_certs=["ca.pem"]))
        binding.TLSConfiguration_setMinTlsVersion.assert_not_called()
        binding.TLSConfiguration_setMaxTlsVersion.assert_not_called()

    def test_handshake_timeout_applied(self):
        from pyiec61850.mms.tls import TLSConfig

        binding = install_binding(self, modules=_TLS_MODULE)
        result = self._create(TLSConfig(ca_certs=["ca.pem"], handshake_timeout_ms=2500))
        binding.TLSConfiguration_setHandshakeTimeout.assert_called_once_with(result, 2500)

    def test_handshake_timeout_not_applied_by_default(self):
        from pyiec61850.mms.tls import TLSConfig

        binding = install_binding(self, modules=_TLS_MODULE)
        self._create(TLSConfig(ca_certs=["ca.pem"]))
        binding.TLSConfiguration_setHandshakeTimeout.assert_not_called()

    def test_handshake_timeout_non_positive_raises_and_destroys(self):
        from pyiec61850.mms.tls import TLSConfig, TLSConfigError

        for bad in (0, -1):
            with self.subTest(timeout=bad):
                binding = install_binding(self, modules=_TLS_MODULE)
                with self.assertRaises(TLSConfigError):
                    self._create(TLSConfig(ca_certs=["ca.pem"], handshake_timeout_ms=bad))
                binding.TLSConfiguration_setHandshakeTimeout.assert_not_called()
                binding.TLSConfiguration_destroy.assert_called_once()

    def test_chain_validation_without_ca_raises(self):
        from pyiec61850.mms.tls import TLSConfig, TLSConfigError

        binding = install_binding(self, modules=_TLS_MODULE)
        # Default TLSConfig() has chain_validation=True but no CA — every
        # handshake would fail; must be rejected at config time.
        with self.assertRaises(TLSConfigError):
            self._create(TLSConfig())
        binding.TLSConfiguration_create.assert_not_called()

    def test_mutual_tls_without_ca_raises(self):
        from pyiec61850.mms.tls import TLSConfig, TLSConfigError

        install_binding(self, modules=_TLS_MODULE)
        with self.assertRaises(TLSConfigError):
            self._create(TLSConfig(own_cert="cert.pem", own_key="key.pem"))

    def test_no_trust_anchor_raises(self):
        from pyiec61850.mms.tls import TLSConfig, TLSConfigError

        binding = install_binding(self, modules=_TLS_MODULE)
        # chain_validation=False with neither CA nor pinning is unusable —
        # there is no accept-any-cert mode.
        with self.assertRaises(TLSConfigError):
            self._create(TLSConfig(chain_validation=False))
        binding.TLSConfiguration_create.assert_not_called()

    def test_pinning_without_ca_allowed(self):
        from pyiec61850.mms.tls import TLSConfig

        binding = install_binding(self, modules=_TLS_MODULE)
        # Pinning is a valid trust anchor with no CA.
        result = self._create(TLSConfig.pinning("server.pem"))
        self.assertEqual(result, binding.TLSConfiguration_create.return_value)
        binding.TLSConfiguration_addAllowedCertificateFromFile.assert_called_once_with(
            result, "server.pem"
        )

    def test_insecure_accepts_no_anchor(self):
        from pyiec61850.mms.tls import TLSConfig

        binding = install_binding(self, modules=_TLS_MODULE)
        # insecure=True needs no CA / pinning and calls setInsecure(True).
        result = self._create(TLSConfig(insecure=True))
        self.assertEqual(result, binding.TLSConfiguration_create.return_value)
        binding.TLSConfiguration_setInsecure.assert_called_once_with(result, True)

    def test_insecure_missing_setter_raises(self):
        from pyiec61850.mms.tls import TLSConfig, TLSConfigError

        binding = install_binding(self, modules=_TLS_MODULE)
        del binding.TLSConfiguration_setInsecure
        with self.assertRaises(TLSConfigError):
            self._create(TLSConfig(insecure=True))

    def test_secure_config_does_not_call_setinsecure(self):
        from pyiec61850.mms.tls import TLSConfig

        binding = install_binding(self, modules=_TLS_MODULE)
        self._create(TLSConfig(ca_certs=["ca.pem"]))
        binding.TLSConfiguration_setInsecure.assert_not_called()

    def test_time_validation_applied(self):
        from pyiec61850.mms.tls import TLSConfig

        binding = install_binding(self, modules=_TLS_MODULE)
        result = self._create(TLSConfig(ca_certs=["ca.pem"], time_validation=False))
        binding.TLSConfiguration_setTimeValidation.assert_called_once_with(result, False)

    def test_time_validation_on_by_default(self):
        from pyiec61850.mms.tls import TLSConfig

        binding = install_binding(self, modules=_TLS_MODULE)
        result = self._create(TLSConfig(ca_certs=["ca.pem"]))
        binding.TLSConfiguration_setTimeValidation.assert_called_once_with(result, True)

    def test_disable_time_validation_missing_setter_raises(self):
        from pyiec61850.mms.tls import TLSConfig, TLSConfigError

        binding = install_binding(self, modules=_TLS_MODULE)
        del binding.TLSConfiguration_setTimeValidation
        with self.assertRaises(TLSConfigError):
            self._create(TLSConfig(ca_certs=["ca.pem"], time_validation=False))

    def test_no_destroy_on_success(self):
        from pyiec61850.mms.tls import TLSConfig

        binding = install_binding(self, modules=_TLS_MODULE)
        self._create(TLSConfig(ca_certs=["ca.pem"]))
        binding.TLSConfiguration_destroy.assert_not_called()


class TestConnectSurfacesTLSErrors(unittest.TestCase):
    """MMSClient.connect() must surface TLS config errors with their own type,
    not mask them as ConnectionFailedError (review finding)."""

    def test_connect_reraises_tls_config_error(self):
        from pyiec61850.mms import MMSClient
        from pyiec61850.mms.tls import TLSConfig, TLSConfigError

        install_binding(self, modules=["pyiec61850.mms.client", "pyiec61850.mms.tls"])
        # TLSConfig() has no trust anchor -> create_tls_configuration raises
        # TLSConfigError; connect() must let it through, not rewrap it.
        client = MMSClient("host", tls=TLSConfig())
        with self.assertRaises(TLSConfigError):
            client.connect()


if __name__ == "__main__":
    unittest.main()
