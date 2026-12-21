#!/usr/bin/env python3
"""
Tests for pyiec61850.sv module - Sampled Values publish/subscribe.

All tests use mocks since the C library isn't available in dev.
"""

import logging
import unittest
from unittest.mock import Mock, patch

logging.disable(logging.CRITICAL)


class TestSVImports(unittest.TestCase):
    """Test SV module imports."""

    def test_import_module(self):
        from pyiec61850 import sv

        self.assertIsNotNone(sv)

    def test_import_subscriber(self):
        from pyiec61850.sv import SVSubscriber

        self.assertIsNotNone(SVSubscriber)

    def test_import_publisher(self):
        from pyiec61850.sv import SVPublisher

        self.assertIsNotNone(SVPublisher)

    def test_import_types(self):
        from pyiec61850.sv import SVMessage

        self.assertIsNotNone(SVMessage)

    def test_import_exceptions(self):
        from pyiec61850.sv import (
            PublishError,
            SVError,
        )

        self.assertTrue(issubclass(PublishError, SVError))


class TestSVMessage(unittest.TestCase):
    """Test SVMessage dataclass."""

    def test_default_creation(self):
        from pyiec61850.sv import SVMessage

        msg = SVMessage()
        self.assertEqual(msg.sv_id, "")
        self.assertEqual(msg.smp_cnt, 0)
        self.assertEqual(msg.values, [])

    def test_creation_with_values(self):
        from pyiec61850.sv import SVMessage

        msg = SVMessage(sv_id="test", smp_cnt=42, values=[1.0, 2.0, 3.0])
        self.assertEqual(msg.sv_id, "test")
        self.assertEqual(len(msg.values), 3)

    def test_to_dict(self):
        from pyiec61850.sv import SVMessage

        msg = SVMessage(sv_id="test", smp_cnt=42)
        d = msg.to_dict()
        self.assertEqual(d["sv_id"], "test")
        self.assertEqual(d["smp_cnt"], 42)


class TestSVSubscriber(unittest.TestCase):
    """Test SVSubscriber class."""

    def test_raises_without_library(self):
        with patch("pyiec61850._libload.have_library", return_value=False):
            from pyiec61850.sv import LibraryNotFoundError, SVSubscriber

            with self.assertRaises(LibraryNotFoundError):
                SVSubscriber("eth0")

    def test_raises_on_empty_interface(self):
        with patch("pyiec61850.sv.subscriber._HAS_IEC61850", True):
            with patch("pyiec61850.sv.subscriber.iec61850"):
                from pyiec61850.sv import ConfigurationError, SVSubscriber

                with self.assertRaises(ConfigurationError):
                    SVSubscriber("")

    def test_creation_success(self):
        with patch("pyiec61850.sv.subscriber._HAS_IEC61850", True):
            with patch("pyiec61850.sv.subscriber.iec61850"):
                from pyiec61850.sv import SVSubscriber

                sub = SVSubscriber("eth0")
                self.assertEqual(sub.interface, "eth0")
                self.assertFalse(sub.is_running)

    def test_set_app_id_valid(self):
        with patch("pyiec61850.sv.subscriber._HAS_IEC61850", True):
            with patch("pyiec61850.sv.subscriber.iec61850"):
                from pyiec61850.sv import SVSubscriber

                sub = SVSubscriber("eth0")
                sub.set_app_id(0x4000)
                self.assertEqual(sub._app_id, 0x4000)

    def test_set_app_id_out_of_range(self):
        with patch("pyiec61850.sv.subscriber._HAS_IEC61850", True):
            with patch("pyiec61850.sv.subscriber.iec61850"):
                from pyiec61850.sv import ConfigurationError, SVSubscriber

                sub = SVSubscriber("eth0")
                with self.assertRaises(ConfigurationError):
                    sub.set_app_id(-1)

    def test_set_listener(self):
        with patch("pyiec61850.sv.subscriber._HAS_IEC61850", True):
            with patch("pyiec61850.sv.subscriber.iec61850"):
                from pyiec61850.sv import SVSubscriber

                sub = SVSubscriber("eth0")
                cb = Mock()
                sub.set_listener(cb)
                self.assertEqual(sub._listener, cb)

    def test_set_listener_while_running_raises(self):
        """set_listener after start() is a silent no-op in the C director, so it
        must raise instead of appearing to work."""
        with patch("pyiec61850.sv.subscriber._HAS_IEC61850", True):
            with patch("pyiec61850.sv.subscriber.iec61850"):
                from pyiec61850.sv import AlreadyStartedError, SVSubscriber

                sub = SVSubscriber("eth0")
                sub._running = True
                with self.assertRaises(AlreadyStartedError):
                    sub.set_listener(Mock())

    def test_start_uses_mac_helper_when_dst_mac_set(self):
        """With a dst_mac set, start() uses the SVSubscriber_createWithDstMac
        binding helper (six byte args + appid), not the plain create."""
        with patch("pyiec61850.sv.subscriber._HAS_IEC61850", True):
            with patch("pyiec61850.sv.subscriber.iec61850") as mock_iec:
                mock_iec.SVReceiver_create.return_value = Mock()
                mock_iec.SVSubscriber_createWithDstMac.return_value = Mock()
                mock_iec.SVReceiver_isRunning.return_value = True

                from pyiec61850.sv import SVSubscriber

                sub = SVSubscriber("eth0")
                sub.set_app_id(0x4000)
                sub.set_dst_mac(b"\x01\x0c\xcd\x04\x00\x01")
                self.addCleanup(sub.stop)
                sub.start()

                mock_iec.SVSubscriber_createWithDstMac.assert_called_once_with(
                    0x01, 0x0C, 0xCD, 0x04, 0x00, 0x01, 0x4000
                )

    def test_start_falls_back_to_none_mac_without_helper(self):
        """Without the helper, start() passes None MAC (APPID-only) and warns."""
        with patch("pyiec61850.sv.subscriber._HAS_IEC61850", True):
            with patch("pyiec61850.sv.subscriber.iec61850") as mock_iec:
                del mock_iec.SVSubscriber_createWithDstMac
                mock_iec.SVReceiver_create.return_value = Mock()
                mock_iec.SVSubscriber_create.return_value = Mock()
                mock_iec.SVReceiver_isRunning.return_value = True

                from pyiec61850.sv import SVSubscriber

                sub = SVSubscriber("eth0")
                sub.set_app_id(0x4000)
                sub.set_dst_mac(b"\x01\x0c\xcd\x04\x00\x01")
                self.addCleanup(sub.stop)
                sub.start()

                mock_iec.SVSubscriber_create.assert_called_once_with(None, 0x4000)

    def test_start_success(self):
        with patch("pyiec61850.sv.subscriber._HAS_IEC61850", True):
            with patch("pyiec61850.sv.subscriber.iec61850") as mock_iec:
                mock_iec.SVReceiver_create.return_value = Mock()
                mock_iec.SVSubscriber_create.return_value = Mock()
                mock_iec.SVReceiver_isRunning.return_value = True

                from pyiec61850.sv import SVSubscriber

                sub = SVSubscriber("eth0")
                sub.set_app_id(0x4000)  # APPID is a required exact-match filter
                sub.start()
                self.assertTrue(sub.is_running)

    def test_start_already_running(self):
        with patch("pyiec61850.sv.subscriber._HAS_IEC61850", True):
            with patch("pyiec61850.sv.subscriber.iec61850"):
                from pyiec61850.sv import AlreadyStartedError, SVSubscriber

                sub = SVSubscriber("eth0")
                sub._running = True
                with self.assertRaises(AlreadyStartedError):
                    sub.start()

    def test_start_receiver_failed(self):
        with patch("pyiec61850.sv.subscriber._HAS_IEC61850", True):
            with patch("pyiec61850.sv.subscriber.iec61850") as mock_iec:
                mock_iec.SVReceiver_create.return_value = Mock()
                mock_iec.SVSubscriber_create.return_value = Mock()
                mock_iec.SVReceiver_isRunning.return_value = False

                from pyiec61850.sv import InterfaceError, SVSubscriber

                sub = SVSubscriber("eth0")
                sub.set_app_id(0x4000)  # APPID is a required exact-match filter
                with self.assertRaises(InterfaceError):
                    sub.start()

    def test_stop(self):
        with patch("pyiec61850.sv.subscriber._HAS_IEC61850", True):
            with patch("pyiec61850.sv.subscriber.iec61850") as mock_iec:
                mock_iec.SVReceiver_create.return_value = Mock()
                mock_iec.SVSubscriber_create.return_value = Mock()
                mock_iec.SVReceiver_isRunning.return_value = True

                from pyiec61850.sv import SVSubscriber

                sub = SVSubscriber("eth0")
                sub.set_app_id(0x4000)  # APPID is a required exact-match filter
                sub.start()
                sub.stop()

                self.assertFalse(sub.is_running)
                mock_iec.SVReceiver_stop.assert_called_once()

    def test_context_manager(self):
        with patch("pyiec61850.sv.subscriber._HAS_IEC61850", True):
            with patch("pyiec61850.sv.subscriber.iec61850") as mock_iec:
                mock_iec.SVReceiver_create.return_value = Mock()
                mock_iec.SVSubscriber_create.return_value = Mock()
                mock_iec.SVReceiver_isRunning.return_value = True

                from pyiec61850.sv import SVSubscriber

                with SVSubscriber("eth0") as sub:
                    sub.set_app_id(0x4000)  # APPID is a required exact-match filter
                    sub.start()
                self.assertFalse(sub.is_running)


class TestSVPublisher(unittest.TestCase):
    """Test SVPublisher class."""

    def test_raises_without_library(self):
        with patch("pyiec61850._libload.have_library", return_value=False):
            from pyiec61850.sv import LibraryNotFoundError, SVPublisher

            with self.assertRaises(LibraryNotFoundError):
                SVPublisher("eth0")

    def test_creation_success(self):
        with patch("pyiec61850.sv.publisher._HAS_IEC61850", True):
            with patch("pyiec61850.sv.publisher.iec61850"):
                from pyiec61850.sv import SVPublisher

                pub = SVPublisher("eth0")
                self.assertEqual(pub.interface, "eth0")
                self.assertFalse(pub.is_running)

    def test_set_sv_id(self):
        with patch("pyiec61850.sv.publisher._HAS_IEC61850", True):
            with patch("pyiec61850.sv.publisher.iec61850"):
                from pyiec61850.sv import SVPublisher

                pub = SVPublisher("eth0")
                pub.set_sv_id("myMU/MSVCB01")
                self.assertEqual(pub._sv_id, "myMU/MSVCB01")

    def test_start_success(self):
        with patch("pyiec61850.sv.publisher._HAS_IEC61850", True):
            with patch("pyiec61850.sv.publisher.iec61850") as mock_iec:
                mock_iec.SVPublisher_create.return_value = Mock()
                mock_asdu = Mock()
                mock_iec.SVPublisher_addASDU.return_value = mock_asdu

                from pyiec61850.sv import SVPublisher

                pub = SVPublisher("eth0")
                pub.start()
                self.assertTrue(pub.is_running)

    def test_start_applies_comm_params_and_smp_rate(self):
        """start() must build a CommParameters from the stored config and apply
        the sample rate to the ASDU (previously it passed None and applied
        nothing)."""
        with patch("pyiec61850.sv.publisher._HAS_IEC61850", True):
            with patch("pyiec61850.sv.publisher.iec61850") as mock_iec:
                mock_comm = Mock()
                mock_iec.CommParameters.return_value = mock_comm
                mock_iec.SVPublisher_create.return_value = Mock()
                mock_asdu = Mock()
                mock_iec.SVPublisher_addASDU.return_value = mock_asdu

                from pyiec61850.sv import SVPublisher

                pub = SVPublisher("eth0")
                pub.set_app_id(0x4001)
                pub.set_vlan(100, 6)
                pub.set_smp_rate(4800)
                self.addCleanup(pub.stop)
                pub.start()

                # CommParameters built and passed to SVPublisher_create.
                self.assertEqual(mock_comm.appId, 0x4001)
                self.assertEqual(mock_comm.vlanId, 100)
                self.assertEqual(mock_comm.vlanPriority, 6)
                mock_iec.CommParameters_setDstAddress.assert_called_once_with(
                    mock_comm, *pub._dst_mac
                )
                mock_iec.SVPublisher_create.assert_called_once_with(mock_comm, "eth0")
                mock_iec.SVPublisher_ASDU_setSmpRate.assert_called_once_with(mock_asdu, 4800)

    def test_publish_not_started(self):
        with patch("pyiec61850.sv.publisher._HAS_IEC61850", True):
            with patch("pyiec61850.sv.publisher.iec61850"):
                from pyiec61850.sv import NotStartedError, SVPublisher

                pub = SVPublisher("eth0")
                with self.assertRaises(NotStartedError):
                    pub.publish_samples([1, 2, 3, 4])

    def test_stop(self):
        with patch("pyiec61850.sv.publisher._HAS_IEC61850", True):
            with patch("pyiec61850.sv.publisher.iec61850") as mock_iec:
                mock_iec.SVPublisher_create.return_value = Mock()
                mock_iec.SVPublisher_addASDU.return_value = Mock()

                from pyiec61850.sv import SVPublisher

                pub = SVPublisher("eth0")
                pub.start()
                pub.stop()

                self.assertFalse(pub.is_running)
                mock_iec.SVPublisher_destroy.assert_called_once()

    def test_context_manager(self):
        with patch("pyiec61850.sv.publisher._HAS_IEC61850", True):
            with patch("pyiec61850.sv.publisher.iec61850") as mock_iec:
                mock_iec.SVPublisher_create.return_value = Mock()
                mock_iec.SVPublisher_addASDU.return_value = Mock()

                from pyiec61850.sv import SVPublisher

                with SVPublisher("eth0") as pub:
                    pub.start()
                mock_iec.SVPublisher_destroy.assert_called()


class TestSVSubscriberCrashPaths(unittest.TestCase):
    """Test SVSubscriber crash paths: start, cleanup, NULL returns."""

    def test_start_receiver_create_null(self):
        """SVReceiver_create returning NULL must raise SubscriptionError."""
        with patch("pyiec61850.sv.subscriber._HAS_IEC61850", True):
            with patch("pyiec61850.sv.subscriber.iec61850") as mock_iec:
                mock_iec.SVReceiver_create.return_value = None

                from pyiec61850.sv import SubscriptionError, SVSubscriber

                sub = SVSubscriber("eth0")
                sub.set_app_id(0x4000)  # APPID is a required exact-match filter
                with self.assertRaises(SubscriptionError):
                    sub.start()

    def test_start_requires_app_id(self):
        """start() without a configured APPID must raise SubscriptionError.

        APPID is an exact-match filter in libiec61850; leaving it unset would
        silently reject every standard SV stream (which use 0x4000).
        """
        with patch("pyiec61850.sv.subscriber._HAS_IEC61850", True):
            with patch("pyiec61850.sv.subscriber.iec61850") as mock_iec:
                mock_iec.SVReceiver_create.return_value = Mock()
                mock_iec.SVSubscriber_create.return_value = Mock()
                mock_iec.SVReceiver_isRunning.return_value = True

                from pyiec61850.sv import SubscriptionError, SVSubscriber

                sub = SVSubscriber("eth0")  # no set_app_id()
                with self.assertRaises(SubscriptionError):
                    sub.start()
                self.assertFalse(sub.is_running)

    def test_start_subscriber_create_null(self):
        """SVSubscriber_create returning NULL must raise SubscriptionError."""
        with patch("pyiec61850.sv.subscriber._HAS_IEC61850", True):
            with patch("pyiec61850.sv.subscriber.iec61850") as mock_iec:
                mock_iec.SVReceiver_create.return_value = Mock()
                mock_iec.SVSubscriber_create.return_value = None

                from pyiec61850.sv import SubscriptionError, SVSubscriber

                sub = SVSubscriber("eth0")
                sub.set_app_id(0x4000)  # APPID is a required exact-match filter
                with self.assertRaises(SubscriptionError):
                    sub.start()

    def test_start_with_app_id_filter(self):
        """start() with app_id set must pass it to SVSubscriber_create."""
        with patch("pyiec61850.sv.subscriber._HAS_IEC61850", True):
            with patch("pyiec61850.sv.subscriber.iec61850") as mock_iec:
                mock_iec.SVReceiver_create.return_value = Mock()
                mock_iec.SVSubscriber_create.return_value = Mock()
                mock_iec.SVReceiver_isRunning.return_value = True

                from pyiec61850.sv import SVSubscriber

                sub = SVSubscriber("eth0")
                sub.set_app_id(0x4000)
                sub.start()

                mock_iec.SVSubscriber_create.assert_called_once_with(None, 0x4000)

    def test_start_with_listener_wires_director(self):
        """start() with a listener must wire the SWIG director (SVSubscriberForPython)."""
        with patch("pyiec61850.sv.subscriber._HAS_IEC61850", True):
            with patch("pyiec61850.sv.subscriber.iec61850") as mock_iec:
                mock_iec.SVReceiver_create.return_value = Mock()
                mock_iec.SVSubscriber_create.return_value = Mock()
                mock_iec.SVReceiver_isRunning.return_value = True
                sv_py = Mock()
                mock_iec.SVSubscriberForPython.return_value = sv_py

                from pyiec61850.sv import SVSubscriber

                sub = SVSubscriber("eth0")
                sub.set_app_id(0x4000)  # APPID is a required exact-match filter
                sub.set_listener(Mock())
                sub.start()

                # The subscriber, handler, and receiver are wired together and
                # the listener is installed via subscribe().
                mock_iec.SVSubscriberForPython.assert_called_once()
                sv_py.setLibiec61850SVSubscriber.assert_called_once()
                sv_py.setEventHandler.assert_called_once()
                sv_py.subscribe.assert_called_once()

                sub.stop()
                # Cleanup severs the director link.
                sv_py.deleteEventHandler.assert_called_once()

    def test_start_unexpected_exception_triggers_cleanup(self):
        """Unexpected exception during start must trigger _cleanup."""
        with patch("pyiec61850.sv.subscriber._HAS_IEC61850", True):
            with patch("pyiec61850.sv.subscriber.iec61850") as mock_iec:
                mock_iec.SVReceiver_create.return_value = Mock()
                mock_iec.SVSubscriber_create.return_value = Mock()
                mock_iec.SVReceiver_addSubscriber.side_effect = RuntimeError("boom")

                from pyiec61850.sv import SubscriptionError, SVSubscriber

                sub = SVSubscriber("eth0")
                sub.set_app_id(0x4000)  # APPID is a required exact-match filter
                with self.assertRaises(SubscriptionError):
                    sub.start()

                self.assertIsNone(sub._receiver)
                self.assertIsNone(sub._subscriber)

    def test_cleanup_destroy_exception_still_clears(self):
        """If SVReceiver_destroy throws, references must still be cleared."""
        with patch("pyiec61850.sv.subscriber._HAS_IEC61850", True):
            with patch("pyiec61850.sv.subscriber.iec61850") as mock_iec:
                mock_iec.SVReceiver_destroy.side_effect = RuntimeError("destroy failed")

                from pyiec61850.sv import SVSubscriber

                sub = SVSubscriber("eth0")
                sub._running = True
                sub._receiver = Mock()
                sub._subscriber = Mock()

                sub.stop()  # Must not raise

                self.assertIsNone(sub._receiver)
                self.assertIsNone(sub._subscriber)
                self.assertFalse(sub.is_running)

    def test_stop_receiver_stop_exception_still_cleans_up(self):
        """If SVReceiver_stop throws, cleanup must still happen."""
        with patch("pyiec61850.sv.subscriber._HAS_IEC61850", True):
            with patch("pyiec61850.sv.subscriber.iec61850") as mock_iec:
                mock_iec.SVReceiver_stop.side_effect = RuntimeError("stop failed")

                from pyiec61850.sv import SVSubscriber

                sub = SVSubscriber("eth0")
                sub._running = True
                sub._receiver = Mock()
                sub._subscriber = Mock()

                sub.stop()  # Must not raise

                self.assertFalse(sub.is_running)
                mock_iec.SVReceiver_destroy.assert_called_once()

    def test_double_stop_no_crash(self):
        """Calling stop() twice must not crash."""
        with patch("pyiec61850.sv.subscriber._HAS_IEC61850", True):
            with patch("pyiec61850.sv.subscriber.iec61850") as mock_iec:
                mock_iec.SVReceiver_create.return_value = Mock()
                mock_iec.SVSubscriber_create.return_value = Mock()
                mock_iec.SVReceiver_isRunning.return_value = True

                from pyiec61850.sv import SVSubscriber

                sub = SVSubscriber("eth0")
                sub.set_app_id(0x4000)  # APPID is a required exact-match filter
                sub.start()
                sub.stop()
                sub.stop()  # Must be no-op
                self.assertFalse(sub.is_running)

    def test_handler_decodes_asdu_values(self):
        """_decode_asdu must decode ASDU INT32 samples into an SVMessage."""
        with patch("pyiec61850.sv.subscriber._HAS_IEC61850", True):
            with patch("pyiec61850.sv.subscriber.iec61850") as mock_iec:
                mock_iec.SVSubscriber_ASDU_getSmpCnt.return_value = 42
                mock_iec.SVSubscriber_ASDU_getConfRev.return_value = 1
                mock_iec.SVSubscriber_ASDU_getDataSize.return_value = 16  # 4 x INT32
                samples = {0: 100, 4: 200, 8: 300, 12: 400}
                mock_iec.SVSubscriber_ASDU_getINT32.side_effect = lambda _a, off: samples[off]

                # A fake ASDU is passed as an argument — never assigned to the
                # director's typed _libiec61850_sv_asdu member (see _decode_asdu).
                from pyiec61850.sv.subscriber import _decode_asdu

                msg = _decode_asdu(object())

                self.assertEqual(msg.smp_cnt, 42)
                self.assertEqual(msg.values, [100, 200, 300, 400])

    def test_handler_empty_dataset(self):
        """An ASDU with a zero-byte data set yields no values and does not crash."""
        with patch("pyiec61850.sv.subscriber._HAS_IEC61850", True):
            with patch("pyiec61850.sv.subscriber.iec61850") as mock_iec:
                mock_iec.SVSubscriber_ASDU_getSmpCnt.return_value = 0
                mock_iec.SVSubscriber_ASDU_getConfRev.return_value = 0
                mock_iec.SVSubscriber_ASDU_getDataSize.return_value = 0

                from pyiec61850.sv.subscriber import _decode_asdu

                msg = _decode_asdu(object())

                self.assertEqual(msg.values, [])

    def test_set_sv_id(self):
        """set_sv_id must store the SV ID."""
        with patch("pyiec61850.sv.subscriber._HAS_IEC61850", True):
            with patch("pyiec61850.sv.subscriber.iec61850"):
                from pyiec61850.sv import SVSubscriber

                sub = SVSubscriber("eth0")
                sub.set_sv_id("testSVID")
                self.assertEqual(sub._sv_id, "testSVID")

    def test_set_sv_id_while_running(self):
        """set_sv_id while running must raise AlreadyStartedError."""
        with patch("pyiec61850.sv.subscriber._HAS_IEC61850", True):
            with patch("pyiec61850.sv.subscriber.iec61850"):
                from pyiec61850.sv import AlreadyStartedError, SVSubscriber

                sub = SVSubscriber("eth0")
                sub._running = True
                with self.assertRaises(AlreadyStartedError):
                    sub.set_sv_id("test")


class TestSVPublisherCrashPaths(unittest.TestCase):
    """Test SVPublisher crash paths: start, publish, stop, cleanup."""

    def test_start_publisher_create_null(self):
        """SVPublisher_create returning NULL must raise PublishError."""
        with patch("pyiec61850.sv.publisher._HAS_IEC61850", True):
            with patch("pyiec61850.sv.publisher.iec61850") as mock_iec:
                mock_iec.SVPublisher_create.return_value = None

                from pyiec61850.sv import PublishError, SVPublisher

                pub = SVPublisher("eth0")
                with self.assertRaises(PublishError):
                    pub.start()

    def test_start_asdu_create_null(self):
        """SVPublisher_addASDU returning NULL must raise PublishError."""
        with patch("pyiec61850.sv.publisher._HAS_IEC61850", True):
            with patch("pyiec61850.sv.publisher.iec61850") as mock_iec:
                mock_iec.SVPublisher_create.return_value = Mock()
                mock_iec.SVPublisher_addASDU.return_value = None

                from pyiec61850.sv import PublishError, SVPublisher

                pub = SVPublisher("eth0")
                with self.assertRaises(PublishError):
                    pub.start()

    def test_start_unexpected_exception_triggers_cleanup(self):
        """Unexpected exception during start must trigger _cleanup."""
        with patch("pyiec61850.sv.publisher._HAS_IEC61850", True):
            with patch("pyiec61850.sv.publisher.iec61850") as mock_iec:
                mock_iec.SVPublisher_create.return_value = Mock()
                mock_iec.SVPublisher_addASDU.return_value = Mock()
                mock_iec.SVPublisher_ASDU_addINT32.side_effect = RuntimeError("boom")

                from pyiec61850.sv import PublishError, SVPublisher

                pub = SVPublisher("eth0")
                with self.assertRaises(PublishError):
                    pub.start()

                self.assertIsNone(pub._publisher)

    def test_publish_success(self):
        """Successful publish path."""
        with patch("pyiec61850.sv.publisher._HAS_IEC61850", True):
            with patch("pyiec61850.sv.publisher.iec61850") as mock_iec:
                mock_iec.SVPublisher_create.return_value = Mock()
                mock_iec.SVPublisher_addASDU.return_value = Mock()

                from pyiec61850.sv import SVPublisher

                pub = SVPublisher("eth0")
                pub.start()
                pub.publish_samples([1000, 2000, 3000, 4000])

                mock_iec.SVPublisher_publish.assert_called_once()
                # smp_cnt should wrap
                self.assertEqual(pub._smp_cnt, 1)

    def test_publish_sample_count_wraps(self):
        """Sample count must wrap at smp_rate."""
        with patch("pyiec61850.sv.publisher._HAS_IEC61850", True):
            with patch("pyiec61850.sv.publisher.iec61850") as mock_iec:
                mock_iec.SVPublisher_create.return_value = Mock()
                mock_iec.SVPublisher_addASDU.return_value = Mock()

                from pyiec61850.sv import SVPublisher

                pub = SVPublisher("eth0")
                pub.set_smp_rate(3)
                pub.start()
                pub.publish_samples([1])
                pub.publish_samples([2])
                pub.publish_samples([3])

                self.assertEqual(pub._smp_cnt, 0)

    def test_publish_exception_raises_publish_error(self):
        """Exception during publish must raise PublishError."""
        with patch("pyiec61850.sv.publisher._HAS_IEC61850", True):
            with patch("pyiec61850.sv.publisher.iec61850") as mock_iec:
                mock_iec.SVPublisher_create.return_value = Mock()
                mock_iec.SVPublisher_addASDU.return_value = Mock()
                mock_iec.SVPublisher_ASDU_setINT32.side_effect = RuntimeError("fail")

                from pyiec61850.sv import PublishError, SVPublisher

                pub = SVPublisher("eth0")
                pub.start()
                with self.assertRaises(PublishError):
                    pub.publish_samples([1])

    def test_cleanup_destroy_exception_still_clears(self):
        """If SVPublisher_destroy throws, references must still be cleared."""
        with patch("pyiec61850.sv.publisher._HAS_IEC61850", True):
            with patch("pyiec61850.sv.publisher.iec61850") as mock_iec:
                mock_iec.SVPublisher_destroy.side_effect = RuntimeError("destroy failed")

                from pyiec61850.sv import SVPublisher

                pub = SVPublisher("eth0")
                pub._running = True
                pub._publisher = Mock()
                pub._asdu = Mock()

                pub.stop()  # Must not raise

                self.assertIsNone(pub._publisher)
                self.assertIsNone(pub._asdu)
                self.assertFalse(pub.is_running)

    def test_double_stop_no_crash(self):
        """Calling stop() twice must not crash."""
        with patch("pyiec61850.sv.publisher._HAS_IEC61850", True):
            with patch("pyiec61850.sv.publisher.iec61850") as mock_iec:
                mock_iec.SVPublisher_create.return_value = Mock()
                mock_iec.SVPublisher_addASDU.return_value = Mock()

                from pyiec61850.sv import SVPublisher

                pub = SVPublisher("eth0")
                pub.start()
                pub.stop()
                pub.stop()  # Must be no-op
                self.assertFalse(pub.is_running)


if __name__ == "__main__":
    unittest.main()
