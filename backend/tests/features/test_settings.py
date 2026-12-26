"""The settings of an institution (feature 25)."""

from __future__ import annotations

from app.models import Institution, Record
from tests.features.conftest import API


def test_settings_and_thresholds(client, world, db):
    h, path = world.h(world.admin), f"{API}/admin/settings"
    before = {s["key"]: s for s in client.get(path, headers=h).json()}["workload.spread_days"]
    assert (before["value"], before["overridden"]) == (7, False)
    updated = client.put(f"{path}/workload.spread_days", headers=h, json={"value": 5}).json()
    assert (updated["value"], updated["overridden"]) == (5, True)
    for key, value in (("workload.thresholds", {"light_max": 0.9, "moderate_max": 0.5, "heavy_max": 1}),
                       ("workload.spread_days", "many"), ("guardian.allowed_fields", ["secrets"])):
        bad = client.put(f"{path}/{key}", headers=h, json={"value": value})
        assert (bad.status_code, bad.json()["code"]) == (400, "INVALID_SETTING")
    assert client.put(f"{path}/nothing", headers=h, json={"value": 1}).status_code == 404
    assert client.delete(f"{path}/workload.spread_days", headers=h).json()["value"] == 7
    threshold = client.post(f"{API}/app/system-thresholds/late-per-day", headers=h, json={"value": "12.5"})
    assert threshold.json()["value"] == "12.5"
    assert {r.action for r in db.query(Record).filter_by(category="config")} == {
        "config.setting_changed", "config.setting_reset"}


def test_both_settings_pages_change_the_same_value(client, world, db):
    h, older = world.h(world.admin), f"{API}/auth/admin/institution/settings"
    client.put(f"{API}/admin/settings/signup.students_open", headers=h, json={"value": False})
    assert client.get(older, headers=h).json()["signup.student_open"] is False
    assert client.patch(older, headers=h, json={"settings": {"clash.suggestion_days": 3}}).status_code == 200
    rows = {s["key"]: s["value"] for s in client.get(f"{API}/admin/settings", headers=h).json()}
    assert rows["clash.suggestion_range_days"] == 3 and rows["signup.students_open"] is False


def test_settings_are_for_administrators_and_stay_in_their_institution(client, world, db):
    for user in (world.student, world.instructor, world.helpdesk):
        assert client.get(f"{API}/admin/settings", headers=world.h(user)).status_code == 403
        assert client.get(f"{API}/app/system-thresholds", headers=world.h(user)).status_code == 403
    assert client.put(f"{API}/admin/settings/workload.spread_days", headers=world.h(world.foreign),
                      json={"value": 3}).status_code == 200
    db.expire_all()
    assert "workload.spread_days" not in db.get(Institution, world.inst.id).settings
