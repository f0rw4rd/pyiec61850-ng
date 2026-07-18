"""
Integration tests for the TLSConfiguration bindings (discussion #21).

These need the real SWIG extension but no server: they exercise the
TLSConfiguration lifecycle, the NULL-safety guards from the interface
patch, and the mms.tls wrapper against real certificate files.

Gated behind PYIEC61850_INTEGRATION=1 like the rest of this directory.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest

from ._fixture import generate_tls_certs, require_native_or_skip


class TestTLSBinding(unittest.TestCase):
    """Raw binding: constants, lifecycle, NULL guards."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.iec61850 = require_native_or_skip()

    def test_config_constant_reports_tls_enabled(self):
        # Was 0 before the interface fix even though the native library had
        # TLS compiled in (discussion #21).
        self.assertEqual(self.iec61850.CONFIG_MMS_SUPPORT_TLS, 1)

    def test_tls_version_constants(self):
        self.assertEqual(self.iec61850.TLS_VERSION_TLS_1_2, 6)
        self.assertEqual(self.iec61850.TLS_VERSION_TLS_1_3, 7)

    def test_create_and_destroy(self):
        cfg = self.iec61850.TLSConfiguration_create()
        self.assertIsNotNone(cfg)
        self.iec61850.TLSConfiguration_destroy(cfg)

    def test_destroy_none_is_noop(self):
        self.iec61850.TLSConfiguration_destroy(None)

    def test_null_config_raises_value_error(self):
        with self.assertRaises(ValueError):
            self.iec61850.TLSConfiguration_setChainValidation(None, True)

    def test_empty_filename_raises_value_error(self):
        cfg = self.iec61850.TLSConfiguration_create()
        try:
            with self.assertRaises(ValueError):
                self.iec61850.TLSConfiguration_setOwnCertificateFromFile(cfg, "")
        finally:
            self.iec61850.TLSConfiguration_destroy(cfg)

    def test_missing_cert_file_returns_false(self):
        cfg = self.iec61850.TLSConfiguration_create()
        try:
            ok = self.iec61850.TLSConfiguration_setOwnCertificateFromFile(
                cfg, "/nonexistent/cert.pem"
            )
            self.assertFalse(ok)
        finally:
            self.iec61850.TLSConfiguration_destroy(cfg)

    def test_version_setters_accept_enum_values(self):
        cfg = self.iec61850.TLSConfiguration_create()
        try:
            self.iec61850.TLSConfiguration_setMinTlsVersion(cfg, self.iec61850.TLS_VERSION_TLS_1_2)
            self.iec61850.TLSConfiguration_setMaxTlsVersion(cfg, self.iec61850.TLS_VERSION_TLS_1_3)
        finally:
            self.iec61850.TLSConfiguration_destroy(cfg)

    def test_time_validation_setter(self):
        cfg = self.iec61850.TLSConfiguration_create()
        try:
            # Both directions must be callable (used by insecure mode).
            self.iec61850.TLSConfiguration_setTimeValidation(cfg, False)
            self.iec61850.TLSConfiguration_setTimeValidation(cfg, True)
        finally:
            self.iec61850.TLSConfiguration_destroy(cfg)


class TestTLSWrapperWithRealCerts(unittest.TestCase):
    """mms.tls wrapper against real certificate files."""

    @classmethod
    def setUpClass(cls) -> None:
        require_native_or_skip()
        if shutil.which("openssl") is None:
            raise unittest.SkipTest("openssl not on PATH (needed to generate TLS certs)")
        cls.certs_dir = tempfile.mkdtemp(prefix="pyiec61850-tls-unit-")
        cls.addClassCleanup(shutil.rmtree, cls.certs_dir, ignore_errors=True)
        try:
            generate_tls_certs(cls.certs_dir)
        except subprocess.CalledProcessError as e:
            # Unavailable environment (e.g. restricted openssl policy) skips,
            # never fails.
            raise unittest.SkipTest(f"openssl cert generation failed: {e}")

    def _path(self, name: str) -> str:
        return os.path.join(self.certs_dir, name)

    def test_mutual_tls_config_roundtrip(self):
        from pyiec61850.mms.tls import (
            TLSConfig,
            TLSVersion,
            create_tls_configuration,
            destroy_tls_configuration,
        )

        cfg = create_tls_configuration(
            TLSConfig(
                own_cert=self._path("client_CA1_1.pem"),
                own_key=self._path("client_CA1_1.key"),
                ca_certs=[self._path("root_CA1.pem")],
                allowed_certs=[self._path("server_CA1_1.pem")],
                min_version=TLSVersion.TLS_1_2,
            )
        )
        self.assertIsNotNone(cfg)
        destroy_tls_configuration(cfg)

    def test_server_auth_only_config_roundtrip(self):
        from pyiec61850.mms.tls import (
            TLSConfig,
            create_tls_configuration,
            destroy_tls_configuration,
        )

        cfg = create_tls_configuration(TLSConfig(ca_certs=[self._path("root_CA1.pem")]))
        self.assertIsNotNone(cfg)
        destroy_tls_configuration(cfg)

    def test_pinning_config_roundtrip(self):
        from pyiec61850.mms.tls import (
            TLSConfig,
            create_tls_configuration,
            destroy_tls_configuration,
        )

        # Pinning a server cert with a client identity but no CA must build a
        # native config successfully.
        cfg = create_tls_configuration(
            TLSConfig.pinning(
                self._path("server_CA1_1.pem"),
                own_cert=self._path("client_CA1_1.pem"),
                own_key=self._path("client_CA1_1.key"),
            )
        )
        self.assertIsNotNone(cfg)
        destroy_tls_configuration(cfg)

    def test_bad_cert_path_raises_config_error(self):
        from pyiec61850.mms.tls import TLSConfig, TLSConfigError, create_tls_configuration

        with self.assertRaises(TLSConfigError):
            create_tls_configuration(
                TLSConfig(
                    own_cert=self._path("does-not-exist.pem"),
                    own_key=self._path("client_CA1_1.key"),
                    ca_certs=[self._path("root_CA1.pem")],
                )
            )

    def test_key_as_cert_raises_config_error(self):
        from pyiec61850.mms.tls import TLSConfig, TLSConfigError, create_tls_configuration

        # A key file is not a certificate — the binding returns false, the
        # wrapper must surface it instead of silently continuing.
        with self.assertRaises(TLSConfigError):
            create_tls_configuration(
                TLSConfig(
                    own_cert=self._path("client_CA1_1.key"),
                    own_key=self._path("client_CA1_1.key"),
                    ca_certs=[self._path("root_CA1.pem")],
                )
            )


if __name__ == "__main__":
    unittest.main()
