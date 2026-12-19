"""Keeping school groups apart: who may ask (401) and what they may see (404, never 403)."""
import pytest

from tests.db.helpers import KEYS, PROBLEM, add_rows, col

GV_KEY = {"X-Api-Key": KEYS["green_valley"]}


@pytest.mark.parametrize("headers", [{}, {"X-Api-Key": ""}, {"X-Api-Key": "gv_live_wrong"}],
                         ids=["no-key", "empty-key", "unknown-key"])
def test_missing_or_unknown_key_is_401(client, headers):
    r = client.get("/v1/tenants/green_valley/datasets/students/versions", headers=headers)
    assert r.status_code == 401
    assert r.headers["content-type"].startswith(PROBLEM)
    assert r.headers["www-authenticate"].startswith("ApiKey")
    assert r.json()["type"].endswith("unauthorized")


def test_the_key_is_checked_before_the_body(client):
    r = client.post("/v1/tenants/green_valley/suggestions", json={"nonsense": True})
    assert r.status_code == 401


@pytest.mark.parametrize("method, path", [
    ("GET", "/datasets/students/versions"),
    ("GET", "/datasets/students/versions/1"),
    ("POST", "/suggestions"),
    ("GET", "/suggestions/00000000-0000-0000-0000-000000000000"),
    ("POST", "/suggestions/00000000-0000-0000-0000-000000000000/approve"),
    ("POST", "/datasets/students/builds"),
    ("GET", "/jobs/00000000-0000-0000-0000-000000000000"),
    ("GET", "/datasets/students/rows"),
    ("GET", "/datasets/students/rejected?version=1"),
    ("POST", "/joins/check"),
])
def test_another_groups_path_is_404_and_looks_like_nothing_exists(client, method, path):
    theirs = client.request(method, f"/v1/tenants/sunrise{path}", headers=GV_KEY, json={})
    made_up = client.request(method, f"/v1/tenants/no_such_group{path}", headers=GV_KEY, json={})
    assert theirs.status_code == made_up.status_code == 404
    assert theirs.headers["content-type"].startswith(PROBLEM)
    assert theirs.json() == made_up.json()  # nothing in the answer tells them the group exists


def test_another_groups_suggestion_id_is_404_under_your_own_path(conn, gv, sr, dataset):
    add_rows(conn, "sunrise", dataset, [{"Code": "A1"}])
    theirs = sr.suggest(dataset, [col("Code", "student_id", pid=True)])
    r = gv.get(f"/suggestions/{theirs['suggestion_id']}")
    assert r.status_code == 404
    r = gv.post(f"/suggestions/{theirs['suggestion_id']}/approve", {})
    assert r.status_code == 404


def test_same_dataset_name_in_two_groups_stays_separate(conn, gv, sr, dataset):
    add_rows(conn, "sunrise", dataset, [{"Code": "A1"}])
    sr.suggest(dataset, [col("Code", "student_id", pid=True)])
    # Green Valley has no rows under this name, so for them the dataset doesn't exist.
    assert gv.get(f"/datasets/{dataset}/versions").status_code == 404
    assert gv.post("/suggestions", {"dataset": dataset, "columns": [col("Code", "student_id")]}).status_code == 404


def test_a_malformed_suggestion_id_is_404_not_an_error(gv):
    r = gv.get("/suggestions/not-a-uuid")
    assert r.status_code == 404
    assert r.headers["content-type"].startswith(PROBLEM)


def test_unknown_route_is_a_problem_too(gv):
    r = gv.get("/nothing/here")
    assert r.status_code == 404
    assert r.headers["content-type"].startswith(PROBLEM)


def test_health_needs_no_key(client):
    assert client.get("/healthz").status_code == 200
