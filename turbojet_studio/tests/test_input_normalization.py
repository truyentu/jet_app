"""Legacy parser compatibility and enum normalization boundaries."""
import unittest

from turbojet_studio.core.ast_gate_engine import ASTGateEngine
from turbojet_studio.core.design_state import DesignStateValidationError
from turbojet_studio.core.input_normalization import normalize_parameter_updates
from turbojet_studio.core.master_graph_loader import load_master_graph
from turbojet_studio.core.parameter_policy import SolvePolicy
from turbojet_studio.llm.gate_fixer import evaluate_diff_what_if
from turbojet_studio.llm.mission_brief_and_narrator import parse_mission_brief_deterministic
from turbojet_studio.solvers.fast_pipeline import FastMDAPipeline
from turbojet_studio.solvers.je180_golden_adapter import build_je180_seed_state


class TestInputNormalization(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.graph = load_master_graph()

    def test_slinger_alias_normalization(self):
        raw = {"fuel_injection_type": "slinger_rotary"}
        result = normalize_parameter_updates(raw, graph=self.graph)
        self.assertEqual(result["fuel_injection_type"], "rotary_slinger")
        self.assertEqual(raw["fuel_injection_type"], "slinger_rotary")
        self.assertEqual(normalize_parameter_updates(result, graph=self.graph), result)

    def test_invalid_enum_rejected(self):
        bad = {"fuel_injection_type": "unlisted"}
        with self.assertRaisesRegex(DesignStateValidationError, "fuel_injection_type.*unlisted"):
            normalize_parameter_updates(bad, graph=self.graph)
        self.assertEqual(normalize_parameter_updates(bad, graph=self.graph, validate_enums=False), bad)

    def test_slinger_mission_to_solver(self):
        seed = build_je180_seed_state(self.graph)
        engine = ASTGateEngine(self.graph)
        parsed = parse_mission_brief_deterministic("slinger", self.graph)
        preview = evaluate_diff_what_if(
            seed, engine.evaluate_all(seed), parsed.extracted_updates, graph=self.graph,
            pipeline=FastMDAPipeline(self.graph), gate_engine=engine,
            policy=SolvePolicy(locked_keys=parsed.explicit_user_keys),
        )
        self.assertTrue(preview.evaluated, preview.error_detail)

    def test_legacy_parser_compatibility(self):
        parsed = parse_mission_brief_deterministic(
            "350 N, OD tối đa 160 mm, slinger, PR_c 4, Tt4 1200 K, pipe diffuser, radial turbine, MAR-M247",
            self.graph,
        )
        self.assertEqual(parsed.extracted_updates["fuel_injection_type"], "slinger_rotary")
        self.assertEqual(parsed.explicit_user_keys, {
            "F_sls_target_N", "OD_max_m", "PR_c", "Tt4_K", "comp_diffuser_type",
            "turbine_arch_type", "fuel_injection_type", "turbine_rotor_material",
        })

    def test_inferred_seeds_are_not_explicit(self):
        for text, expected in [("mini", set()), ("50 N", {"F_sls_target_N"}), ("350 N", {"F_sls_target_N"})]:
            parsed = parse_mission_brief_deterministic(text, self.graph)
            self.assertIn("OD_max_m", parsed.extracted_updates)
            self.assertEqual(parsed.explicit_user_keys, expected)

    def test_named_parameters_and_compact_mach(self):
        parsed = parse_mission_brief_deterministic("F_sls_target_N=350 N, M0.6, Tt4_K=1180", self.graph)
        self.assertEqual(parsed.explicit_user_keys, {"F_sls_target_N", "M0", "Tt4_K"})
        self.assertEqual(parsed.extracted_updates["M0"], 0.6)
