"""Tests for immutable `DesignState` (690 params) and SHA-256 hash-chained `AuditLedger`."""

from __future__ import annotations

import json
import math
import tempfile
import unittest
from dataclasses import FrozenInstanceError
from pathlib import Path

from turbojet_studio.core.audit_ledger import (
    AuditLedger,
    AuditLedgerError,
    GENESIS_HASH,
    redact_secrets,
)
from turbojet_studio.core.design_state import DesignState, DesignStateValidationError
from turbojet_studio.core.master_graph_loader import default_repo_root, load_master_graph


class TestDesignStateImmutabilityAndValidation(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.graph = load_master_graph()

    def test_golden_seed_completeness_and_deep_immutability(self) -> None:
        state = DesignState.from_master_graph_golden(
            self.graph,
            auxiliary_context={"nested": {"a": 1}, "items": [{"rni_inlet": 0.45}]},
        )
        self.assertEqual(len(state), 690)
        self.assertEqual(len(state.state_sha256), 64)
        self.assertEqual(state.revision, 0)
        self.assertIsNone(state.parent_sha256)

        with self.assertRaises(TypeError):
            state.values["PR_c"] = 5.0  # type: ignore[index]
        with self.assertRaises(FrozenInstanceError):
            state.revision = 99  # type: ignore[misc]
        with self.assertRaises(TypeError):
            state.auxiliary_context["nested"]["a"] = 2  # type: ignore[index]
        with self.assertRaises(TypeError):
            state.auxiliary_context["items"][0]["rni_inlet"] = 9.0  # type: ignore[index]

    def test_functional_update_lineage_diff_and_roundtrip(self) -> None:
        s0 = DesignState.from_master_graph_golden(self.graph)
        s1 = s0.with_updates({"PR_c": 4.2, "Tt4_K": 1180.0}, graph=self.graph, provenance="trade_point")
        self.assertEqual(s1.revision, 1)
        self.assertEqual(s1.parent_sha256, s0.state_sha256)
        self.assertNotEqual(s1.state_sha256, s0.state_sha256)
        self.assertEqual(s0["PR_c"], 4.5)  # Original state untouched
        self.assertEqual(s1["PR_c"], 4.2)

        delta = s0.diff(s1)
        self.assertEqual(set(delta.keys()), {"PR_c", "Tt4_K"})
        self.assertEqual(delta["PR_c"], (4.5, 4.2))

        raw = json.loads(s1.to_json())
        restored = DesignState.from_dict(raw, graph=self.graph)
        self.assertEqual(restored.state_sha256, s1.state_sha256)
        self.assertEqual(len(restored.bus_values(self.graph)), 32)

        # Tampering with serialized JSON value without updating SHA-256 must fail
        raw["values"]["PR_c"] = 4.3
        with self.assertRaises(DesignStateValidationError):
            DesignState.from_dict(raw, graph=self.graph)

        # Stripping state_sha256 from serialized payload must also fail by default
        del raw["state_sha256"]
        with self.assertRaises(DesignStateValidationError):
            DesignState.from_dict(raw, graph=self.graph)

        # Equivalent int vs float numeric representation yields identical SHA-256 and empty diff
        s_int = s0.with_updates({"PR_c": 4}, graph=self.graph)
        s_flt = s0.with_updates({"PR_c": 4.0}, graph=self.graph)
        self.assertEqual(s_int.diff(s_flt), {})
        self.assertEqual(s_int.state_sha256, s_flt.state_sha256)

    def test_strict_type_nan_range_and_null_guards(self) -> None:
        s0 = DesignState.from_master_graph_golden(self.graph)

        # Unknown key
        with self.assertRaises(DesignStateValidationError):
            s0.with_updates({"nonexistent_param_xyz": 1.0}, graph=self.graph)

        # Missing key on direct create
        incomplete = dict(s0.values)
        del incomplete["PR_c"]
        with self.assertRaises(DesignStateValidationError):
            DesignState.create(incomplete, graph=self.graph)

        # Bool passed to numeric parameter (bool subclasses int in Python!)
        with self.assertRaises(DesignStateValidationError):
            s0.with_updates({"PR_c": True}, graph=self.graph)

        # Int passed to bool parameter
        with self.assertRaises(DesignStateValidationError):
            s0.with_updates({"in718_rotor_allowed": 0}, graph=self.graph)

        # NaN / Inf prohibited
        for bad in (float("nan"), float("inf"), -float("inf")):
            with self.assertRaises(DesignStateValidationError):
                s0.with_updates({"PR_c": bad}, graph=self.graph)

        # Out-of-range blocked by default, permitted only when validate_ranges=False
        with self.assertRaises(DesignStateValidationError):
            s0.with_updates({"PR_c": 999.0}, graph=self.graph, validate_ranges=True)
        s_oob = s0.with_updates({"PR_c": 999.0}, graph=self.graph, validate_ranges=False)
        self.assertEqual(s_oob["PR_c"], 999.0)

        # Non-nullable required parameter rejects None
        with self.assertRaises(DesignStateValidationError):
            s0.with_updates({"PR_c": None}, graph=self.graph)

        # Conditionally-nullable & nullable parameters accept None cleanly
        s_null = s0.with_updates(
            {"surrogate_ood_mahalanobis_dist": None, "bearing_dynamic_C_N": None},
            graph=self.graph,
        )
        self.assertIsNone(s_null["bearing_dynamic_C_N"])

        # Bogus enum string value rejected strictly
        with self.assertRaises(DesignStateValidationError):
            s0.with_updates({"turbine_arch_type": "totally_bogus_enum_xyz"}, graph=self.graph)


class TestAuditLedgerIntegrityAndGovernance(unittest.TestCase):
    def test_file_backed_hash_chain_reload_and_tamper_detection(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            lpath = Path(td) / "audit_chain.jsonl"
            ledger = AuditLedger(lpath)
            e0 = ledger.record("GRAPH_LOADED", {"params": 690}, actor="loader", state_sha256=None)
            e1 = ledger.record("MDA_SOLVE", {"F_net_N": 800.0}, actor="fast_pipeline", state_sha256="abc123")
            e2 = ledger.record("GATE_EVALUATION", {"hb_failed": 0}, actor="deterministic_ast_gate_engine", state_sha256="abc123")

            self.assertEqual(e0.prev_entry_sha256, GENESIS_HASH)
            self.assertEqual(e1.prev_entry_sha256, e0.entry_sha256)
            self.assertEqual(e2.prev_entry_sha256, e1.entry_sha256)

            ok, errs = ledger.verify_chain(reload_from_disk=True)
            self.assertTrue(ok, f"Expected valid chain, got errors: {errs}")

            # Reopen existing ledger from disk cleanly
            ledger2 = AuditLedger(lpath)
            self.assertEqual(len(ledger2), 3)
            self.assertEqual(ledger2.head_sha256, e2.entry_sha256)

            # Tamper a single value on disk -> MUST be caught!
            raw_text = lpath.read_text(encoding="utf-8")
            tampered = raw_text.replace("800.0", "800.1", 1)
            lpath.write_text(tampered, encoding="utf-8")

            ok_after, errs_after = ledger2.verify_chain(reload_from_disk=True)
            self.assertFalse(ok_after)
            self.assertTrue(any("tamper" in e.lower() for e in errs_after))
            with self.assertRaises(AuditLedgerError):
                AuditLedger(lpath)

    def test_secret_redaction_and_governance_blocks(self) -> None:
        fake_gemini = "AIzaSyA1B2C3D4E5F6G7H8I9J0K1L2M3N4O5P6"
        fake_openai = "sk-proj-abcdef1234567890abcdef1234567890"
        with tempfile.TemporaryDirectory() as td:
            lpath = Path(td) / "secrets_test.jsonl"
            ledger = AuditLedger(lpath)
            ledger.record(
                "LLM_CALL",
                {
                    "api_key": "super_secret_value",
                    "note": f"tried {fake_gemini} and {fake_openai}",
                    "nested": {"authorization": "Bearer abcdefghijklmnopqrstuv"},
                },
                actor="cloud_advisor",
            )
            disk_text = lpath.read_text(encoding="utf-8")
            self.assertNotIn("super_secret_value", disk_text)
            self.assertNotIn(fake_gemini, disk_text)
            self.assertNotIn(fake_openai, disk_text)
            self.assertNotIn("abcdefghijklmnopqrstuv", disk_text)
            self.assertIn("[REDACTED_SECRET]", disk_text)

            # GATE-08-07: LLM/advisor actors are strictly prohibited from authoring GATE_EVALUATION entries
            for bad_actor in ("cloud_llm", "gemini_llm_advisor", "openai_agent"):
                with self.assertRaises(AuditLedgerError):
                    ledger.record("GATE_EVALUATION", {"verdict": "ACCEPT"}, actor=bad_actor)

            # Nested dicts inside sensitive keys are fully redacted
            nested_redacted = redact_secrets({"api_key": {"value": "my_real_secret_123", "list": ["s2", 99]}})
            self.assertEqual(nested_redacted["api_key"]["value"], "[REDACTED_SECRET]")
            self.assertEqual(nested_redacted["api_key"]["list"], ["[REDACTED_SECRET]", "[REDACTED_SECRET]"])

            # In-memory AuditEntry.payload is deeply immutable
            e_mem = ledger.record("IMMUTABLE_CHECK", {"k": {"inner": 1}})
            with self.assertRaises(TypeError):
                e_mem.payload["k"] = "tampered"  # type: ignore[index]
            with self.assertRaises(TypeError):
                e_mem.payload["k"]["inner"] = 2  # type: ignore[index]

    def test_refuses_writes_into_readonly_protected_directories(self) -> None:
        root = default_repo_root()
        for rel in (
            "cycle/evil.jsonl",
            "CYCLE/evil.jsonl",
            "papers/evil.jsonl",
            "docs/software_specs/evil.jsonl",
            "DOCS/SOFTWARE_SPECS/new_sub/evil.jsonl",
            "fea/evil.jsonl",
        ):
            with self.assertRaises(AuditLedgerError):
                AuditLedger(root / rel, repo_root=root)
            # Default repo_root fallback must ALSO protect read-only directories!
            with self.assertRaises(AuditLedgerError):
                AuditLedger(root / rel)


if __name__ == "__main__":
    unittest.main()
