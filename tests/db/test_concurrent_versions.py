"""Two identical suggestions at the same moment must still make one version.

Without the per-dataset lock, both requests read "no version yet" and both try to save version 1:
one gets a unique-violation (a 500) or, worse, two versions get saved under different numbers.
"""
import threading
import time

from app.repo import versions as version_repo
from tests.db.helpers import add_rows, col

REQUESTS = 6


def test_identical_suggestions_at_once_make_one_version(conn, gv, dataset, monkeypatch):
    # Widen the gap between "read the latest version" and "save the next one" to 0.2 s. Without the
    # lock all six requests would read "no version yet" inside that gap and collide every time; with
    # it they take turns. (Checked: with the lock taken out, this test fails.)
    read_latest = version_repo.latest

    def slow_latest(*args, **kwargs):
        found = read_latest(*args, **kwargs)
        time.sleep(0.2)
        return found

    monkeypatch.setattr(version_repo, "latest", slow_latest)
    add_rows(conn, "green_valley", dataset, [{"Code": f"S{i}"} for i in range(1, 501)])
    design = [col("Code", "student_id", pid=True)]
    start = threading.Barrier(REQUESTS)
    responses = []

    def send():
        start.wait()  # every thread fires at the same instant
        responses.append(gv.post("/suggestions", {"dataset": dataset, "columns": design}))

    threads = [threading.Thread(target=send) for _ in range(REQUESTS)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert [r.status_code for r in responses] == [201] * REQUESTS
    assert {r.json()["version"] for r in responses} == {1}
    assert sorted(r.json()["change_type"] for r in responses if r.json()["change_type"]) == ["first_version"]
    (count,) = conn.execute("SELECT count(*) FROM schema_versions WHERE dataset = %s", (dataset,)).fetchone()
    assert count == 1
