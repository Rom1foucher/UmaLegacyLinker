from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from uma_legacy_linker.skill_catalog import (
    CONDITION_FIELDS,
    direct_support_hint_sources,
    generate_skill_catalogs,
    white_skills_by_catalog_key,
)


def _skill_data_columns() -> list[str]:
    columns = ["id INTEGER PRIMARY KEY", "group_id INTEGER", "rarity INTEGER DEFAULT 1",
               "grade_value INTEGER DEFAULT 0", "skill_category INTEGER DEFAULT 0",
               "tag_id TEXT DEFAULT ''", "is_general_skill INTEGER DEFAULT 1",
               "disable_singlemode INTEGER DEFAULT 0"]
    columns += [f"{field} TEXT DEFAULT ''" for field in CONDITION_FIELDS]
    for slot in (1, 2):
        columns += [f"{name}_{slot} INTEGER DEFAULT 0" for name in
                    ("float_ability_time", "ability_time_usage", "float_cooldown_time")]
        for effect in (1, 2, 3):
            columns += [f"{name}_{slot}_{effect} INTEGER DEFAULT 0" for name in
                        ("ability_type", "ability_value_usage", "additional_activate_type",
                         "ability_value_level_usage", "float_ability_value",
                         "target_type", "target_value")]
    return columns


def _build_shifted_spark_mdb(path: Path) -> None:
    """Mirror the Global MDB: from group 21008 on, Spark groups hint the next skill group."""
    connection = sqlite3.connect(path)
    connection.execute(f"CREATE TABLE skill_data ({', '.join(_skill_data_columns())})")
    connection.execute('CREATE TABLE text_data (category INTEGER, "index" INTEGER, text TEXT)')
    connection.execute("CREATE TABLE succession_factor (factor_id INTEGER, factor_group_id INTEGER,"
                       " rarity INTEGER, factor_type INTEGER)")
    connection.execute("CREATE TABLE succession_factor_effect (id INTEGER PRIMARY KEY,"
                       " factor_group_id INTEGER, effect_id INTEGER, target_type INTEGER,"
                       " value_1 INTEGER, value_2 INTEGER)")
    skills = {201601: (20160, "Groundwork"), 210081: (21008, "Past My Limits"),
              210082: (21008, "Eyes on the Goal"), 210091: (21009, "Racing Spirit: Speed"),
              210012: (21001, "Ignited Spirit SPD")}
    sparks = {20160: ("Groundwork", 201601), 21008: ("Racing Spirit: Speed", 210091),
              21014: ("Racing Spirit: Speed +", 210091), 21020: ("Eyes on the Goal", 210082),
              21001: ("Ignited Spirit SPD", 210012), 21021: ("Ignited Spirit: Speed +", 210012)}
    for skill_id, (group_id, name) in skills.items():
        connection.execute("INSERT INTO skill_data (id, group_id) VALUES (?, ?)", (skill_id, group_id))
        connection.execute("INSERT INTO text_data VALUES (47, ?, ?)", (skill_id, name))
    for group_id, (name, hinted) in sparks.items():
        factor_id = group_id * 100 + 1
        connection.execute("INSERT INTO succession_factor VALUES (?, ?, 1, 4)", (factor_id, group_id))
        connection.execute("INSERT INTO text_data VALUES (147, ?, ?)", (factor_id, name))
        connection.execute("INSERT INTO succession_factor_effect (factor_group_id, effect_id,"
                           " target_type, value_1, value_2) VALUES (?, 1, 41, ?, 1)",
                           (group_id, hinted))
    connection.commit()
    connection.close()


class SkillCatalogAcquisitionTests(unittest.TestCase):
    def test_direct_support_hint_sources_count_distinct_cards(self) -> None:
        connection = sqlite3.connect(":memory:")
        connection.row_factory = sqlite3.Row
        self.addCleanup(connection.close)
        connection.execute(
            """
            CREATE TABLE single_mode_hint_gain (
                id INTEGER PRIMARY KEY,
                support_card_id INTEGER NOT NULL,
                hint_gain_type INTEGER NOT NULL,
                hint_value_1 INTEGER NOT NULL
            )
            """
        )
        connection.executemany(
            """
            INSERT INTO single_mode_hint_gain
                (support_card_id, hint_gain_type, hint_value_1)
            VALUES (?, ?, ?)
            """,
            [
                (1001, 0, 2001),
                (1001, 0, 2001),
                (1002, 0, 2001),
                (1003, 1, 2001),
                (1004, 0, 2002),
            ],
        )

        available, sources = direct_support_hint_sources(connection)

        self.assertTrue(available)
        self.assertEqual(sources[2001]["direct_support_hint_card_count"], 2)
        self.assertEqual(sources[2001]["direct_support_hint_card_ids"], [1001, 1002])
        self.assertEqual(sources[2002]["direct_support_hint_card_count"], 1)

    def test_missing_hint_table_is_unknown_instead_of_zero(self) -> None:
        connection = sqlite3.connect(":memory:")
        connection.row_factory = sqlite3.Row
        self.addCleanup(connection.close)

        available, sources = direct_support_hint_sources(connection)

        self.assertFalse(available)
        self.assertEqual(sources, {})


class WhiteSparkMappingTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        _build_shifted_spark_mdb(root / "master.mdb")
        result = generate_skill_catalogs(root / "master.mdb", root / "out")
        self.catalog = json.loads(result.skills_path.read_text(encoding="utf-8"))
        self.groups = {g["factor_group_id"]: g for g in self.catalog["white_skill_spark_groups"]}
        self.skills = {s["skill_id"]: s for s in self.catalog["skills"]}

    def test_spark_maps_to_the_skill_its_effect_hints(self) -> None:
        self.assertEqual(self.groups[21008]["inherit_skill_id"], 210091)
        self.assertEqual(self.groups[21008]["mapping_status"], "factor_effect_hint")
        self.assertEqual(self.groups[21020]["inherit_skill_id"], 210082)
        self.assertEqual(self.groups[21021]["inherit_skill_id"], 210012)
        self.assertEqual(self.groups[20160]["inherit_skill_id"], 201601)

    def test_skills_carry_the_spark_of_the_skill_they_belong_to(self) -> None:
        speed = self.skills[210091]["white_spark"]
        self.assertEqual(speed["catalog_key"], "racing_spirit_speed")
        self.assertTrue(speed["is_inherited_hint_variant"])
        self.assertEqual(self.skills[210081]["white_spark"]["catalog_key"], "eyes_on_the_goal")
        self.assertFalse(self.skills[210081]["white_spark"]["is_inherited_hint_variant"])
        self.assertEqual(self.skills[210012]["white_spark"]["catalog_key"], "ignited_spirit_spd")

    def test_every_spark_key_resolves_to_its_hinted_skill(self) -> None:
        by_key = white_skills_by_catalog_key(self.catalog)
        self.assertEqual(by_key["racing_spirit_speed"]["skill_id"], 210091)
        self.assertEqual(by_key["eyes_on_the_goal"]["skill_id"], 210082)
        self.assertEqual(by_key["ignited_spirit_speed"]["skill_id"], 210012)
        self.assertEqual(by_key["ignited_spirit_spd"]["skill_id"], 210012)
        self.assertEqual(by_key["groundwork"]["skill_id"], 201601)

    def test_name_match_remains_the_fallback_without_hint_effects(self) -> None:
        catalog = {"white_skill_spark_groups": [],
                   "skills": [{"skill_id": 1, "white_spark": {"catalog_key": "k",
                                                               "is_inherited_hint_variant": False}},
                              {"skill_id": 2, "white_spark": {"catalog_key": "k",
                                                               "is_inherited_hint_variant": True}}]}
        self.assertEqual(white_skills_by_catalog_key(catalog)["k"]["skill_id"], 2)


if __name__ == "__main__":
    unittest.main()
