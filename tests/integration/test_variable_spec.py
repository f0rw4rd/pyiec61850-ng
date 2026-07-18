"""
Integration tests for MmsVariableSpecification support against
server_example_basic_io: the high-level MMSClient.get_variable_spec, the raw
binding lifecycle (including the destroy that was impossible before
mms_type_spec.h was wrapped), and the NULL-safety guards.
"""

from __future__ import annotations

import unittest

from pyiec61850.mms.exceptions import ReadError
from pyiec61850.mms.utils import (
    LinkedListGuard,
    MmsVariableSpecGuard,
    safe_linked_list_to_list,
    unpack_result,
)

from ._fixture import LD_NAME, REF_MX_FLOAT, IntegrationServerCase

REF_MX_MAG = f"{LD_NAME}/GGIO1.AnIn1.mag"


class TestGetVariableSpec(IntegrationServerCase):
    """High-level MMSClient.get_variable_spec."""

    def test_float_leaf(self):
        spec = self.client.get_variable_spec(REF_MX_FLOAT, fc="MX")
        self.assertEqual(spec.type_name, "FLOAT")
        # The top-level spec returned by IedConnection_getVariableSpecification
        # carries no name (only structure children are named).
        self.assertIsNone(spec.name)
        self.assertEqual(spec.children, [])
        self.assertEqual(spec.size, 32)

    def test_fc_suffix_in_reference(self):
        spec = self.client.get_variable_spec(f"{REF_MX_FLOAT}[MX]")
        self.assertEqual(spec.type_name, "FLOAT")

    def test_structure_recurses(self):
        spec = self.client.get_variable_spec(REF_MX_MAG, fc="MX")
        self.assertEqual(spec.type_name, "STRUCTURE")
        self.assertGreaterEqual(len(spec.children), 1)
        child_names = [c.name for c in spec.children]
        self.assertIn("f", child_names)
        f_child = spec.children[child_names.index("f")]
        self.assertEqual(f_child.type_name, "FLOAT")

    def test_nonexistent_reference_raises(self):
        with self.assertRaises(ReadError):
            self.client.get_variable_spec(f"{LD_NAME}/GGIO1.DoesNotExist", fc="MX")


class TestRawVariableSpecBinding(IntegrationServerCase):
    """Raw binding: lifecycle, child access, tuple-returning ByName, guards."""

    def _get_spec(self, reference: str):
        import pyiec61850.pyiec61850 as iec61850

        result = iec61850.IedConnection_getVariableSpecification(
            self.client._connection, reference, iec61850.IEC61850_FC_MX
        )
        spec, error, ok = unpack_result(result)
        self.assertTrue(ok, f"getVariableSpecification failed with error {error}")
        self.assertIsNotNone(spec)
        return spec

    def test_lifecycle_and_accessors(self):
        import pyiec61850.pyiec61850 as iec61850

        with MmsVariableSpecGuard(self._get_spec(REF_MX_FLOAT)) as guard:
            self.assertEqual(
                iec61850.MmsVariableSpecification_getType(guard.spec), iec61850.MMS_FLOAT
            )
            # Top-level client-side specs are anonymous; getName must return
            # None (not crash) for them.
            self.assertIsNone(iec61850.MmsVariableSpecification_getName(guard.spec))
            self.assertEqual(iec61850.MmsVariableSpecification_getSize(guard.spec), 32)
        # Guard destroyed the spec (was a guaranteed leak before the fix).

    def test_child_by_name_returns_tuple(self):
        import pyiec61850.pyiec61850 as iec61850

        with MmsVariableSpecGuard(self._get_spec(REF_MX_MAG)) as guard:
            child, index = iec61850.MmsVariableSpecification_getChildSpecificationByName(
                guard.spec, "f"
            )
            self.assertIsNotNone(child)
            self.assertGreaterEqual(index, 0)
            self.assertEqual(iec61850.MmsVariableSpecification_getType(child), iec61850.MMS_FLOAT)

            missing, missing_index = iec61850.MmsVariableSpecification_getChildSpecificationByName(
                guard.spec, "nope"
            )
            self.assertIsNone(missing)
            self.assertEqual(missing_index, -1)

    def test_structure_elements_list(self):
        import pyiec61850.pyiec61850 as iec61850

        with MmsVariableSpecGuard(self._get_spec(REF_MX_MAG)) as guard:
            with LinkedListGuard(
                iec61850.MmsVariableSpecification_getStructureElements(guard.spec)
            ) as elements:
                names = safe_linked_list_to_list(elements.list)
        self.assertIn("f", names)

    def test_null_spec_raises_value_error(self):
        import pyiec61850.pyiec61850 as iec61850

        with self.assertRaises(ValueError):
            iec61850.MmsVariableSpecification_getType(None)

    def test_destroy_none_is_noop(self):
        import pyiec61850.pyiec61850 as iec61850

        iec61850.MmsVariableSpecification_destroy(None)


if __name__ == "__main__":
    unittest.main()
