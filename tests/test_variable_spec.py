#!/usr/bin/env python3
"""
Tests for MmsVariableSpecification support: safe destroy, guard, the
variable_spec_to_python converter, and MMSClient.get_variable_spec.

All tests use the faithful binding fake (no C library needed).
"""

import logging
import unittest
from unittest.mock import Mock, patch

from .support import connected_client, install_binding

logging.disable(logging.CRITICAL)

# MmsType values (mms_common.h)
_MMS_ARRAY = 0
_MMS_STRUCTURE = 1
_MMS_BOOLEAN = 2
_MMS_FLOAT = 6


def _wire_spec_tree(binding, tree):
    """Wire MmsVariableSpecification_* accessors to serve a dict-based tree.

    A node is {"name": str|None, "type": int, "size": int,
    "children": [node, ...], "element": node|None}. Node identity (the dict
    object) stands in for the native pointer.
    """

    def by_node(field, default=None):
        def get(node, *args):
            return node.get(field, default)

        return get

    binding.MmsVariableSpecification_getType.side_effect = by_node("type", 0)
    binding.MmsVariableSpecification_getName.side_effect = by_node("name")
    binding.MmsVariableSpecification_getSize.side_effect = by_node("size", -1)
    binding.MmsVariableSpecification_getChildSpecificationByIndex.side_effect = (
        lambda node, i: node["children"][i]
    )
    binding.MmsVariableSpecification_getArrayElementSpecification.side_effect = by_node("element")
    return tree


class TestSafeVariableSpecDestroy(unittest.TestCase):
    def test_none_is_noop(self):
        install_binding(self)
        from pyiec61850.mms.utils import safe_variable_spec_destroy

        safe_variable_spec_destroy(None)  # must not raise

    def test_destroy_called(self):
        binding = install_binding(self)
        from pyiec61850.mms.utils import safe_variable_spec_destroy

        spec = Mock()
        safe_variable_spec_destroy(spec)
        binding.MmsVariableSpecification_destroy.assert_called_once_with(spec)

    def test_destroy_error_logged_not_raised(self):
        binding = install_binding(self)
        binding.MmsVariableSpecification_destroy.side_effect = RuntimeError("boom")
        from pyiec61850.mms.utils import safe_variable_spec_destroy

        safe_variable_spec_destroy(Mock())  # must not raise

    def test_raises_without_library(self):
        with patch("pyiec61850._libload.have_library", return_value=False):
            from pyiec61850.mms.exceptions import LibraryNotFoundError
            from pyiec61850.mms.utils import safe_variable_spec_destroy

            with self.assertRaises(LibraryNotFoundError):
                safe_variable_spec_destroy(Mock())


class TestMmsVariableSpecGuard(unittest.TestCase):
    def test_destroys_on_exit(self):
        binding = install_binding(self)
        from pyiec61850.mms.utils import MmsVariableSpecGuard

        spec = Mock()
        with MmsVariableSpecGuard(spec) as guard:
            self.assertIs(guard.spec, spec)
        binding.MmsVariableSpecification_destroy.assert_called_once_with(spec)
        self.assertIsNone(guard.spec)

    def test_none_spec_no_destroy(self):
        binding = install_binding(self)
        from pyiec61850.mms.utils import MmsVariableSpecGuard

        with MmsVariableSpecGuard(None) as guard:
            self.assertIsNone(guard.spec)
        binding.MmsVariableSpecification_destroy.assert_not_called()

    def test_destroys_on_exception(self):
        binding = install_binding(self)
        from pyiec61850.mms.utils import MmsVariableSpecGuard

        spec = Mock()
        with self.assertRaises(ValueError):
            with MmsVariableSpecGuard(spec):
                raise ValueError("boom")
        binding.MmsVariableSpecification_destroy.assert_called_once_with(spec)


class TestVariableSpecToPython(unittest.TestCase):
    def test_none_returns_none(self):
        install_binding(self)
        from pyiec61850.mms.utils import variable_spec_to_python

        self.assertIsNone(variable_spec_to_python(None))

    def test_simple_float(self):
        binding = install_binding(self)
        node = _wire_spec_tree(
            binding, {"name": "f", "type": _MMS_FLOAT, "size": 32, "children": []}
        )
        from pyiec61850.mms.utils import variable_spec_to_python

        spec = variable_spec_to_python(node)
        self.assertEqual(spec.name, "f")
        self.assertEqual(spec.mms_type, _MMS_FLOAT)
        self.assertEqual(spec.type_name, "FLOAT")
        self.assertEqual(spec.size, 32)
        self.assertEqual(spec.children, [])

    def test_structure_recurses(self):
        binding = install_binding(self)
        node = _wire_spec_tree(
            binding,
            {
                "name": "mag",
                "type": _MMS_STRUCTURE,
                "size": 2,
                "children": [
                    {"name": "f", "type": _MMS_FLOAT, "size": 32, "children": []},
                    {"name": "b", "type": _MMS_BOOLEAN, "size": -1, "children": []},
                ],
            },
        )
        from pyiec61850.mms.utils import variable_spec_to_python

        spec = variable_spec_to_python(node)
        self.assertEqual(spec.type_name, "STRUCTURE")
        self.assertEqual(len(spec.children), 2)
        self.assertEqual(spec.children[0].name, "f")
        self.assertEqual(spec.children[0].type_name, "FLOAT")
        self.assertEqual(spec.children[1].name, "b")
        self.assertEqual(spec.children[1].type_name, "BOOLEAN")

    def test_array_element_becomes_child(self):
        binding = install_binding(self)
        node = _wire_spec_tree(
            binding,
            {
                "name": "arr",
                "type": _MMS_ARRAY,
                "size": 4,
                "children": [],
                "element": {"name": None, "type": _MMS_FLOAT, "size": 32, "children": []},
            },
        )
        from pyiec61850.mms.utils import variable_spec_to_python

        spec = variable_spec_to_python(node)
        self.assertEqual(spec.type_name, "ARRAY")
        self.assertEqual(spec.size, 4)
        self.assertEqual(len(spec.children), 1)
        self.assertEqual(spec.children[0].type_name, "FLOAT")
        self.assertIsNone(spec.children[0].name)

    def test_unknown_type_name(self):
        binding = install_binding(self)
        node = _wire_spec_tree(binding, {"name": "x", "type": 42, "size": -1, "children": []})
        from pyiec61850.mms.utils import variable_spec_to_python

        spec = variable_spec_to_python(node)
        self.assertEqual(spec.type_name, "UNKNOWN(42)")


class TestClientGetVariableSpec(unittest.TestCase):
    def _spec_node(self):
        return {"name": "f", "type": _MMS_FLOAT, "size": 32, "children": []}

    def test_success_and_destroy(self):
        client, binding = connected_client(self)
        node = _wire_spec_tree(binding, self._spec_node())
        binding.IedConnection_getVariableSpecification.return_value = (node, 0)

        spec = client.get_variable_spec("simpleIOGenericIO/GGIO1.AnIn1.mag.f", fc="MX")

        self.assertEqual(spec.type_name, "FLOAT")
        args = binding.IedConnection_getVariableSpecification.call_args[0]
        self.assertEqual(args[1], "simpleIOGenericIO/GGIO1.AnIn1.mag.f")
        self.assertEqual(args[2], 1)  # IEC61850_FC_MX
        # The native spec must be destroyed after conversion.
        binding.MmsVariableSpecification_destroy.assert_called_once_with(node)

    def test_fc_suffix_parsed(self):
        client, binding = connected_client(self)
        node = _wire_spec_tree(binding, self._spec_node())
        binding.IedConnection_getVariableSpecification.return_value = (node, 0)

        client.get_variable_spec("simpleIOGenericIO/GGIO1.AnIn1.mag.f[MX]")

        args = binding.IedConnection_getVariableSpecification.call_args[0]
        self.assertEqual(args[1], "simpleIOGenericIO/GGIO1.AnIn1.mag.f")
        self.assertEqual(args[2], 1)

    def test_error_raises_read_error(self):
        client, binding = connected_client(self)
        binding.IedConnection_getVariableSpecification.return_value = (None, 22)
        from pyiec61850.mms.exceptions import ReadError

        with self.assertRaises(ReadError):
            client.get_variable_spec("simpleIOGenericIO/GGIO1.AnIn1.mag.f")

    def test_null_spec_raises_read_error(self):
        client, binding = connected_client(self)
        binding.IedConnection_getVariableSpecification.return_value = (None, 0)
        from pyiec61850.mms.exceptions import ReadError

        with self.assertRaises(ReadError):
            client.get_variable_spec("simpleIOGenericIO/GGIO1.AnIn1.mag.f")

    def test_not_connected_raises(self):
        install_binding(self)
        from pyiec61850.mms import MMSClient
        from pyiec61850.mms.exceptions import NotConnectedError

        client = MMSClient()
        with self.assertRaises(NotConnectedError):
            client.get_variable_spec("simpleIOGenericIO/GGIO1.AnIn1.mag.f")


if __name__ == "__main__":
    unittest.main()
