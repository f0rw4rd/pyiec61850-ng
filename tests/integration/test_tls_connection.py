"""
Integration tests: real MMS-over-TLS association against libiec61850's
tls_server_example (mutual TLS, freshly generated certificates).

The server pins the client certificate (allowOnlyKnownCertificates) and the
client validates the server certificate against the generated CA, so this
exercises both directions of the TLS handshake plus normal MMS traffic over
the encrypted association.
"""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest

from pyiec61850.mms import MMSClient
from pyiec61850.mms.exceptions import ConnectionFailedError
from pyiec61850.mms.tls import TLSConfig

from ._fixture import (
    LD_NAME,
    REF_MX_FLOAT,
    TLSServerCase,
    generate_tls_certs,
)


class TestTLSConnection(TLSServerCase):
    """Mutual-TLS client against tls_server_example (simpleIOGenericIO model)."""

    def test_connected_over_tls(self):
        self.assertTrue(self.client.is_connected)

    def test_get_logical_devices_over_tls(self):
        devices = self.client.get_logical_devices()
        self.assertIn(LD_NAME, devices)

    def test_read_value_over_tls(self):
        value = self.client.read_value(REF_MX_FLOAT, fc="MX")
        self.assertIsInstance(value, float)

    def test_get_variable_spec_over_tls(self):
        spec = self.client.get_variable_spec(REF_MX_FLOAT, fc="MX")
        self.assertEqual(spec.type_name, "FLOAT")

    def test_reconnect_over_tls(self):
        # A second TLS association must work after a clean disconnect
        # (fresh native TLSConfiguration per connect).
        self.client.disconnect()
        self.client.connect()
        self.assertTrue(self.client.is_connected)
        self.assertIn(LD_NAME, self.client.get_logical_devices())

    # -- handshake failure modes (same fixture: they must raise cleanly, --
    # -- not hang or crash, and don't mutate server state)              --

    def test_plain_client_rejected_by_tls_server(self):
        plain = MMSClient(self.host, self.port)
        with self.assertRaises(ConnectionFailedError):
            plain.connect(timeout=3000)

    def test_wrong_ca_rejected_by_client(self):
        # A parallel, unrelated certificate set: its CA did not sign the
        # server's certificate, so chain validation must fail the handshake.
        other_dir = tempfile.mkdtemp(prefix="pyiec61850-tls-other-")
        self.addCleanup(shutil.rmtree, other_dir, ignore_errors=True)
        generate_tls_certs(other_dir)

        wrong = MMSClient(
            self.host,
            self.port,
            tls=TLSConfig(
                own_cert=os.path.join(other_dir, "client_CA1_1.pem"),
                own_key=os.path.join(other_dir, "client_CA1_1.key"),
                ca_certs=[os.path.join(other_dir, "root_CA1.pem")],
            ),
        )
        with self.assertRaises(ConnectionFailedError):
            wrong.connect(timeout=3000)


if __name__ == "__main__":
    unittest.main()
