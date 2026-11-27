from __future__ import annotations
import os
from copy import deepcopy

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication, QLabel

from ui_qt.context import AppContext
from ui_qt.layout_audit import _dispose_widget, audit_window, child_bounds_issues
from ui_qt.theme import application_stylesheet
from ui_qt import typography
from ui_qt.transfer_versus import versus_model
from ui_qt.transfer_versus_dialog import TransferVersusDialog
from ui_qt.transfer_versus_grouped import ContextColumn, GroupedVersus
from uma_legacy_linker.application import SettingsStore
from uma_legacy_linker.transfer_comparison import factor_inventory


def example():
    def member(blue, white):
        return {"card_name": "Costume", "factors": {"by_type": {
            "blue_stat": [{"name": "Stamina", "stars": blue}],
            "white_skill": [{"name": "Groundwork", "stars": white}],
        }}}
    left = member(1, 3)
    left["when_used_as_parent"] = {"grandparent_1": member(2, 1),
                                  "grandparent_2": member(1, 0)}
    right = member(3, 1)
    right["when_used_as_parent"] = {"grandparent_1": member(1, 0),
                                   "grandparent_2": member(1, 0)}
    target = {
        "trained_chara_id": 2, "card_id": 100101, "comparison_group": "costume",
        "uma_name": "Special Week", "card_name": "[Une tenue dont le nom est particulièrement long] Special Week",
        "rank_score": 18769, "rank": 20, "status": "keep", "selected_in_portfolio": True,
        "transfer_reason": {"code": "carries_asset", "subject": "3★ Stamina"},
        "comparison_veteran": right,
        "comparison_profiles": {"parent": {"context": [70.]}, "grandparent": {"context": [65.]}},
    }
    role = {"role": "parent", "context_key": "context", "contexts": ["context"], "ace_index": 0,
            "surface": "turf", "distance": "long", "style": "late_surger", "held": True,
            "holder": target, "other_holder": target, "score": 60, "best": 70, "gap": 10.}
    candidate = {
        "trained_chara_id": 1, "card_id": 100101, "comparison_group": "costume",
        "uma_name": "Special Week", "card_name": "[Une tenue dont le nom est particulièrement long] Special Week",
        "rank_score": 17684, "rank": 20, "status": "safe_transfer",
        "transfer_reason": {"code": "replaced_by", "refs": [target], "roles": [role]},
        "dominated_by": {**target, "context_deltas": [
            {"role": "parent", "context_key": "context", "delta": 10.,
             "candidate_score": 60., "replacement_score": 70.}]},
        "comparison_veteran": left,
        "comparison_profiles": {"parent": {"context": [60.]}, "grandparent": {"context": [50.]}},
    }
    model = {"contexts": {"context": {"surface": "turf", "distance": "long", "style": "late_surger",
              "aces": [{"card_name": "Un Ace dont le nom complet est volontairement long"}]}}}
    return candidate, target, model


@pytest.fixture(autouse=True)
def saved_sparks(monkeypatch):
    def compare(candidate, target, model, key, index, role):
        inventories = [factor_inventory(record, role) for record in (candidate, target)]
        factors = []
        for identity in set(inventories[0]) | set(inventories[1]):
            left, right = [inventory.get(identity, {}) for inventory in inventories]
            factors.append({"key": identity, "type": identity[0],
                            "name": left.get("name") or right.get("name"),
                            "priority": max(left.get("stars", 0), right.get("stars", 0), 1)})
        return {"available": True, "all_factors": factors}
    monkeypatch.setattr("ui_qt.transfer_versus.spark_duel", compare)


@pytest.mark.parametrize("code", [
    "replaced_by", "covered_by", "outclassed", "holds_role",
    "carries_asset", "loop_carrier", "last_copy", "protected", "insufficient",
])
def test_each_verdict_has_an_honest_comparison_or_a_single_identity(code):
    candidate, target, model = example()
    reason = candidate["transfer_reason"]
    reason["code"] = code
    if code in {"holds_role", "carries_asset", "loop_carrier", "last_copy", "insufficient"}:
        candidate["status"] = "review" if code == "insufficient" else "keep"
        reason["refs"] = []
        candidate.pop("dominated_by", None)
    if code in {"last_copy", "insufficient"}:
        reason["roles"] = []
    if code == "carries_asset":
        reason["subject"] = "3★ Stamina"
        reason["roles"] = []
        candidate["portfolio_required_for"] = [{"kind": "blue_3star", "label": "3★ Stamina"}]
    if code == "loop_carrier":
        reason["loop_projects"] = [{"project": "pace", "project_label": "Pace", "rule": "character",
                                    "looped": 2, "direct": 3}]
        candidate["portfolio_required_for"] = [
            {"kind": "loop_project", "project_key": "pace", "rule": "character",
             "project_skills": ["groundwork"]}]
    if code == "protected":
        candidate["status"] = "protected"
        reason["model_status"] = "safe_transfer"
    data = versus_model(candidate, [candidate, target], model, {}, lambda text: text, "fr")
    assert data.title
    if code in {"last_copy", "insufficient"}:
        assert data.opponents == []
    else:
        assert data.opponents[0].record["trained_chara_id"] == 2
        assert data.opponents[0].rows
        assert len(data.opponents[0].rows) <= 5


def test_asset_equality_uses_own_stars_and_loop_uses_presence():
    candidate, target, model = example()
    for record in (candidate, target):
        record["comparison_veteran"]["factors"]["by_type"]["blue_stat"][0]["stars"] = 3
    candidate.pop("dominated_by")
    candidate["transfer_reason"] = {
        "code": "covered_by", "refs": [target], "roles": [],
        "covered_requirements": [{"kind": "blue_3star", "label": "3★ Stamina", "refs": [target]}],
    }
    opponent = versus_model(candidate, [candidate, target], model, {}, lambda s: s, "fr").opponents[0]
    asset = next(row for row in opponent.rows if row.kind == "blue_stat")
    assert asset.left == asset.right == (3,)
    assert asset.own

    candidate["status"] = "keep"
    candidate["transfer_reason"] = {
        "code": "loop_carrier", "roles": [], "loop_projects": [
            {"project": "pace", "project_label": "Pace", "rule": "character", "looped": 2, "direct": 3}]}
    candidate["portfolio_required_for"] = [
        {"kind": "loop_project", "project_key": "pace", "rule": "character",
         "project_skills": ["groundwork"]}]
    row = versus_model(candidate, [candidate, target], model, {}, lambda s: s, "fr").opponents[0].rows[0]
    assert row.presence and row.left == (1, 1, 0) and row.right == (1, 0, 0)


def test_unchanged_sparks_hidden_and_extra_differences_accounted_for():
    candidate, target, model = example()
    candidate.pop("dominated_by")
    for index in range(15):
        candidate["comparison_veteran"]["factors"]["by_type"]["white_skill"].append(
            {"name": f"Long skill name {index}", "stars": 1})
    # Keep an unchanged weighted Spark as well.
    for record in (candidate, target):
        record["comparison_veteran"]["factors"]["by_type"]["white_skill"].append(
            {"name": "Identical", "stars": 2})
    opponent = versus_model(candidate, [candidate, target], model, {}, lambda s: s, "fr").opponents[0]
    assert len(opponent.rows) <= 5
    assert opponent.omitted
    assert opponent.identical == 1
    assert "Identical" not in [row.name for row in opponent.rows + opponent.omitted]


def test_gp_only_comparison_has_one_source_group():
    candidate, target, model = example()
    candidate.pop("dominated_by")
    candidate["transfer_reason"]["roles"][0]["role"] = "grandparent"
    opponent = versus_model(candidate, [candidate, target], model, {}, lambda s: s, "fr").opponents[0]
    assert opponent.mode == "grandparent"
    assert opponent.rows
    assert all(len(row.left) == len(row.right) == 1 for row in opponent.rows)


def test_dialog_fits_long_french_labels_and_resets_when_selection_changes(tmp_path):
    app = QApplication.instance() or QApplication([])
    store = SettingsStore(tmp_path / "settings.json")
    store.update({"ui_language": "fr", "output_dir": str(tmp_path / "output")})
    context = AppContext(store)
    candidate, target, model = example()
    original_font, original_sheet = app.font(), app.styleSheet()
    original_scale = dict(typography.TYPE_SCALE_PT)
    try:
        for scheme in ("dark", "light"):
            for scale in (1., 1.5):
                typography.TYPE_SCALE_PT.update({key: value*scale for key, value in original_scale.items()})
                app.setStyleSheet(application_stylesheet(scheme, "olive"))
                font = QFont(original_font)
                font.setPointSizeF(10*scale)
                app.setFont(font)
                panel = TransferVersusDialog(context, [candidate, target], model, {})
                panel.set_candidate(candidate)
                panel.show()
                for width, height in ((760, 500), (1600, 1000)):
                    panel.resize(width, height)
                    app.processEvents()
                    assert audit_window(panel) == []
                    assert child_bounds_issues(panel) == []
                    assert all(strip.accessibleName() for strip in panel.pip_strips)
                    assert panel.row_widgets
                last = deepcopy(candidate)
                last.pop("dominated_by")
                last["transfer_reason"] = {"code": "last_copy", "roles": [], "refs": []}
                panel.set_candidate(last)
                app.processEvents()
                assert not panel.row_widgets and not panel.pip_strips
                panel.set_candidate(candidate)
                app.processEvents()
                assert panel.row_widgets and not panel.pip_strips
                _dispose_widget(panel, app)
    finally:
        typography.TYPE_SCALE_PT.update(original_scale)
        app.setFont(original_font)
        app.setStyleSheet(original_sheet)



def test_a_unique_asset_carrier_explains_that_it_is_the_last_copy():
    candidate, _, model = example()
    candidate.pop("dominated_by")
    candidate.update(status="keep", same_card_copy_count=1)
    candidate["transfer_reason"] = {"code": "carries_asset", "subject": "3★ Stamina", "roles": []}
    data = versus_model(candidate, [candidate], model, {}, lambda s: s, "fr")
    assert data.title == "Dernière copie"
    assert "Seule copie" in data.subtitle
    assert not data.opponents


def test_covered_copy_without_serialized_roles_reconstructs_its_comparison():
    candidate, target, model = example()
    candidate.pop("dominated_by")
    candidate["transfer_reason"] = {"code": "covered_by", "refs": [target], "roles": [],
                                    "gap_role": {"role": "parent", "context_key": "context"}}
    # Both fit within the same tolerance band.
    candidate["comparison_profiles"]["parent"]["context"] = [69.]
    opponent = versus_model(candidate, [candidate, target], model, {}, lambda s: s, "fr").opponents[0]
    assert opponent.roles
    assert opponent.rows
    assert opponent.mode == opponent.roles[0]["role"]


def test_primary_gp_case_does_not_mix_in_parent_stars():
    candidate, target, model = example()
    candidate.pop("dominated_by")
    primary = deepcopy(candidate["transfer_reason"]["roles"][0])
    primary["role"] = "grandparent"
    candidate["transfer_reason"]["roles"].append(primary)
    candidate["transfer_reason"]["gap_role"] = {"role": "grandparent", "context_key": "context"}
    opponent = versus_model(candidate, [candidate, target], model, {}, lambda s: s, "fr").opponents[0]
    assert len(opponent.roles) == 1
    assert opponent.mode == "grandparent"
    assert all(len(row.left) == 1 for row in opponent.rows)


def test_disappearing_own_white_is_an_explicit_concession():
    candidate, target, model = example()
    candidate["comparison_veteran"]["factors"]["by_type"]["white_skill"].append(
        {"name": "Top Pick", "stars": 3})
    opponent = versus_model(candidate, [candidate, target], model, {}, lambda s: s, "fr").opponents[0]
    row = next(row for row in opponent.rows if row.name == "Top Pick")
    assert row.own and row.pinned
    assert row.left == (3,) and row.right == (0,)
    assert opponent.rows.index(row) >= opponent.favorable_count


def test_roleless_transfer_shows_the_selected_copy_and_raw_lineage_whites():
    candidate, target, _model = example()
    candidate.update(status="recommended_transfer", card_name="[Wild Top Gear] Vodka")
    candidate["transfer_reason"] = {"code": "outclassed", "roles": [], "refs": []}
    candidate["comparison_profiles"] = {"parent": {}, "grandparent": {}}
    candidate["comparison_veteran"]["factors"]["by_type"]["red_aptitude"] = [
        {"name": "Mile", "stars": 3}]
    candidate["comparison_veteran"]["factors"]["by_type"]["white_skill"] = [
        {"name": "Pedal to the Metal", "stars": 2}]
    target.update(status="keep", selected_in_portfolio=True, rank_score=16939)
    target["comparison_profiles"] = {"parent": {}, "grandparent": {}}
    target["comparison_veteran"]["factors"]["by_type"]["red_aptitude"] = [
        {"name": "Mile", "stars": 3}]
    target["comparison_veteran"]["factors"]["by_type"]["white_skill"] = [
        {"name": "Groundwork", "stars": 2}]

    data = versus_model(candidate, [candidate, target], {}, {}, lambda text: text, "fr")
    assert data.title == "Une copie de ce costume suffit"
    assert "Wild Top Gear" in data.opponents[0].subtitle
    assert data.opponents[0].record["trained_chara_id"] == target["trained_chara_id"]
    assert data.opponents[0].mode == "parent"
    assert {row.name for row in data.opponents[0].rows} == {"Pedal to the Metal", "Groundwork"}

    target["transfer_reason"] = {"code": "carries_asset", "subject": "3★ Mile", "roles": []}
    target["card_name"] = "[Wild Top Gear] Vodka"
    target["uma_name"] = "Vodka"
    target["portfolio_required_for"] = [{"kind": "pink_3star", "label": "3★ Mile"}]
    kept = versus_model(target, [candidate, target], {}, {}, lambda text: text, "fr")
    assert kept.title == "Copie gardée pour le costume"
    assert "Wild Top Gear" in kept.opponents[0].subtitle


def test_future_gp_collapses_ancestor_spark_cells_and_context_is_human_readable(tmp_path):
    app = QApplication.instance() or QApplication([])
    store = SettingsStore(tmp_path / "settings.json")
    store.update({"ui_language": "fr", "output_dir": str(tmp_path / "output")})
    context = AppContext(store)
    candidate, target, model = example()
    candidate.pop("dominated_by", None)
    role = deepcopy(candidate["transfer_reason"]["roles"][0])
    role.update(role="grandparent", held=False, holder=target, other_holder=target)
    candidate["transfer_reason"] = {"code": "covered_by", "refs": [target], "roles": [role]}
    target["selected_in_portfolio"] = True
    model["contexts"]["context"].update({"course_key": "cm23_nakayama_2000_turf"})
    panel = TransferVersusDialog(context, [candidate, target], model, {})
    panel.set_candidate(candidate)
    panel.show()
    app.processEvents()
    grouped = panel.findChild(GroupedVersus)
    context_column = panel.findChild(ContextColumn)
    assert grouped is not None and grouped.role == "grandparent"
    assert context_column is not None
    assert not any("Hors rôle" in label.text() for label in panel.findChildren(QLabel))
    visible_text = " ".join(label.text() for label in panel.findChildren(QLabel))
    assert "cm23_nakayama_2000" not in visible_text.casefold()
    assert "CM23 Nakayama 2000 m" in visible_text
    assert audit_window(panel) == []
    assert child_bounds_issues(panel) == []
    _dispose_widget(panel, app)


def test_irrelevant_red_aptitude_is_dimmed_for_the_selected_role():
    role = {"surface": "dirt", "distance": "mile", "style": "front_runner"}
    member = {"factors": {"by_type": {"red_aptitude": [
        {"name": "Turf", "stars": 2}]}}}
    assert TransferVersusDialog._factor_relevant(member, "red_aptitude", role) is False
    member["factors"]["by_type"]["red_aptitude"] = [{"name": "Mile", "stars": 3}]
    assert TransferVersusDialog._factor_relevant(member, "red_aptitude", role) is True


def test_vodka_copy_choice_uses_the_portfolio_selected_copy_even_without_roles():
    candidate, target, _model = example()
    candidate.update(status="recommended_transfer", rank_score=16797)
    candidate["transfer_reason"] = {"code": "outclassed", "roles": [], "refs": []}
    candidate["comparison_profiles"] = {"parent": {}, "grandparent": {}}
    selected = deepcopy(target)
    selected.update(trained_chara_id=5345, status="keep", rank_score=16939,
                    selected_in_portfolio=True)
    selected["comparison_profiles"] = {"parent": {}, "grandparent": {}}
    nonselected = deepcopy(target)
    nonselected.update(trained_chara_id=3513, status="recommended_transfer",
                       rank_score=16797, selected_in_portfolio=False)
    data = versus_model(candidate, [candidate, nonselected, selected], {}, {}, lambda s: s, "fr")
    assert len(data.opponents) == 1
    assert data.opponents[0].record["trained_chara_id"] == 5345


@pytest.mark.parametrize("roleless", [False, True])
def test_dialog_uses_opponent_context_instead_of_candidate_default(tmp_path, monkeypatch, roleless):
    app = QApplication.instance() or QApplication([])
    store = SettingsStore(tmp_path / "settings.json")
    store.update({"output_dir": str(tmp_path / "output"), "online_images_enabled": 0})
    context = AppContext(store)
    candidate, target, model = example()
    model["contexts"]["front"] = {
        "surface": "dirt", "distance": "mile", "style": "front_runner",
        "aces": [{"card_id": 7}],
    }
    candidate["best_parent_context"] = {"context_key": "front", "ace_card_id": 7}
    if roleless:
        candidate.pop("dominated_by")
        candidate["status"] = "keep"
        candidate["transfer_reason"] = {
            "code": "carries_asset", "subject": "3★ Stamina", "roles": [],
        }
    else:
        candidate["transfer_reason"]["roles"].insert(0, {
            "role": "parent", "context_key": "front", "ace_index": 0,
        })
    from ui_qt import transfer_versus_dialog as dialog_module
    original = dialog_module.versus_for
    contexts = []
    def capture(*args, **kwargs):
        data = original(*args, **kwargs)
        contexts.append(data["context"])
        return data
    monkeypatch.setattr(dialog_module, "versus_for", capture)
    panel = TransferVersusDialog(context, [candidate, target], model, {})
    try:
        panel.set_candidate(candidate)
        assert contexts
        if roleless:
            assert contexts[-1]["key"] is None
            assert contexts[-1]["origin"] == "none"
        else:
            assert panel.model_data.opponents[0].roles[0]["context_key"] == "context"
            assert contexts[-1]["key"] == "context"
            assert contexts[-1]["profile"] == "Turf · Long · Late Surger"
    finally:
        _dispose_widget(panel, app)
