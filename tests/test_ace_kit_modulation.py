from __future__ import annotations

import sqlite3
import unittest

from uma_legacy_linker.parent_optimizer import ace_kit_weight_lookup, ace_kit_white_skills
from uma_legacy_linker.scoring_config import ScoringConfigError, validate_scoring_config


def _catalog():
    def skill(skill_id, name, rarity, key):
        return {"skill_id": skill_id, "name": name, "rarity": rarity,
                "white_spark": {"catalog_key": key} if key else None}
    return {"skills": [
        skill(1, "Uma Stan", 1, "uma_stan"),
        skill(2, "Corner Adept", 1, "corner_adept"),
        skill(3, "Professor of Curvature", 2, "corner_adept"),
        skill(4, "Focus", 1, "focus"),
        skill(5, "Unique", 3, None),
    ]}


def _connection():
    connection = sqlite3.connect(":memory:")
    connection.execute("CREATE TABLE card_data (id INTEGER, available_skill_set_id INTEGER)")
    connection.execute("CREATE TABLE available_skill_set (available_skill_set_id INTEGER, skill_id INTEGER, need_rank INTEGER)")
    connection.execute("INSERT INTO card_data VALUES (100101, 7)")
    connection.executemany("INSERT INTO available_skill_set VALUES (7, ?, ?)",
                           [(1, 0), (3, 3), (4, 4), (5, 0)])
    return connection


class AceKitTests(unittest.TestCase):
    def test_only_white_skills_of_the_kit_count(self):
        kit = ace_kit_white_skills(_connection(), 100101, _catalog())
        self.assertEqual(set(kit), {"uma_stan", "focus"})  # the Gold does not make Corner Adept redundant
        self.assertEqual(kit["uma_stan"]["kind"], "innate")
        self.assertEqual(kit["focus"]["kind"], "awakening")

    def test_unknown_card_or_missing_tables_give_no_kit(self):
        self.assertEqual(ace_kit_white_skills(_connection(), 999, _catalog()), {})
        self.assertEqual(ace_kit_white_skills(sqlite3.connect(":memory:"), 100101, _catalog()), {})

    def test_lookup_is_modulated_only_when_enabled(self):
        kit = ace_kit_white_skills(_connection(), 100101, _catalog())
        base = {"uma_stan": 0.8, "focus": 0.5, "corner_adept": 0.6}.get
        config = {"ace_kit": {"enabled": True, "kit_multiplier": 0.6}}
        lookup, diagnostics = ace_kit_weight_lookup(base, kit, config)
        self.assertAlmostEqual(lookup("uma_stan"), 0.48)
        self.assertAlmostEqual(lookup("focus"), 0.3)
        self.assertAlmostEqual(lookup("corner_adept"), 0.6)
        self.assertEqual(set(diagnostics["skills"]), {"uma_stan", "focus"})
        disabled, diagnostics = ace_kit_weight_lookup(base, kit, {"ace_kit": {"enabled": False}})
        self.assertIs(disabled, base)
        self.assertFalse(diagnostics["enabled"])

    def test_validation_rejects_multiplier_above_one(self):
        from uma_legacy_linker.application import default_scoring_path
        from uma_legacy_linker.scoring_config import read_json_object
        config = read_json_object(default_scoring_path())
        validate_scoring_config(config)
        config["ace_kit"]["kit_multiplier"] = 1.5
        with self.assertRaises(ScoringConfigError):
            validate_scoring_config(config)


if __name__ == "__main__":
    unittest.main()
