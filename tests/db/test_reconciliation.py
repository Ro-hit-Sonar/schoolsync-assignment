"""Reconciliation invariants, checked at scale through the API only, the way an outside test would.

The questions an auditor asks of any pipeline that turns raw records into numbers people trust:
- Is every raw row accounted for, exactly once? (control totals)
- Is anything counted twice? (duplicates, re-sent files, joins, re-runs)
- Are amounts exact? (no float drift)
- Can every number be traced back to its source row? (lineage)
- Does a re-run or a change of version keep totals that shouldn't change?
"""
import json
import threading
from collections import Counter
from decimal import Decimal

import psycopg
import pytest
from psycopg.types.json import Jsonb

from tests.db.helpers import Api, col

GV, SR = "green_valley", "sunrise"


def copy_raw(conn: psycopg.Connection, tenant: str, dataset: str, rows: list[dict], source_file: str) -> None:
    """Raw rows, numbered from 1, loaded the fast way (COPY), as the seed loader stores them."""
    with conn.cursor() as cur, cur.copy(
            "COPY raw_records (tenant_id, dataset, source_file, source_row, row_data) FROM STDIN") as copy:
        for i, row in enumerate(rows, 1):
            copy.write_row((tenant, dataset, source_file, i, Jsonb(row)))


def approved(api: Api, dataset: str, columns: list[dict]) -> int:
    result = api.suggest(dataset, columns)
    assert result["decision"] == "approved", [c for c in result["checks"] if not c["passed"]]
    return result["version"]


def built(api: Api, dataset: str, version: int) -> dict:
    job = api.build(dataset, version, timeout=120)
    assert job["status"] == "succeeded", job
    return job


def exact_rows(api: Api, dataset: str, version: int | None = None, limit: int = 1000) -> list[dict]:
    """Every clean row, with decimals read as Decimal (not float), so sums can be checked exactly."""
    out, cursor = [], None
    while True:
        params = {"limit": limit, **({"version": version} if version else {}), **({"cursor": cursor} if cursor else {})}
        r = api.get(f"/datasets/{dataset}/rows", params=params)
        assert r.status_code == 200, r.text
        body = json.loads(r.text, parse_float=Decimal)
        out += body["rows"]
        cursor = body["next_cursor"]
        if not cursor:
            return out


ID_MARKS = [col("Code", "student_id", pid=True), col("Marks", "marks", "integer", empty=True)]


# --------------------------------------------------------------------------- 1 and 2: control totals at scale

BIG = 100_000
MESSY = [
    {"Code": "S1", "Marks": "5"},        # duplicate_id: S1 is in the first file
    {"Code": "S2", "Marks": "6"},        # duplicate_id
    {"Code": " ", "Marks": "7"},         # empty_not_allowed: blank ID
    {"Marks": "8"},                      # empty_not_allowed: no ID at all
    {"Code": "N1", "Marks": "x"},        # cannot_convert
    {"Code": "N2", "Marks": "1.5"},      # cannot_convert
    {"Code": " ", "Marks": "y"},         # two bad values in one row: still one rejected row
    {"Code": "N3", "Marks": ""},         # loads: Marks may be empty
    {"Code": "N4", "Marks": "-12"},      # loads
]


@pytest.fixture(scope="module")
def big(client, test_db_url):
    """100,000 rows approved on a clean file (1 bad value in 1,000), then a messy file arrives."""
    api, dataset = Api(client, GV), "recon_big"
    with psycopg.connect(test_db_url, autocommit=True) as conn:
        conn.execute("DELETE FROM raw_records WHERE tenant_id = %s AND dataset = %s", (GV, dataset))
        rows = [{"Code": f"S{i}", "Marks": "bad" if i % 1000 == 0 else str(i % 100)} for i in range(1, BIG + 1)]
        copy_raw(conn, GV, dataset, rows, "a_term1.csv")
        version = approved(api, dataset, ID_MARKS)  # 100 bad in 100,000: exactly the 0.1% limit
        copy_raw(conn, GV, dataset, MESSY, "b_upload.csv")
        job = built(api, dataset, version)
        raw = conn.execute("SELECT source_file, source_row FROM raw_records WHERE tenant_id = %s AND dataset = %s",
                           (GV, dataset)).fetchall()
    return {"job": job, "rows": exact_rows(api, dataset, version), "raw": raw,
            "rejected": api.pages(dataset, "rejected", version=version, limit=1000)}


def test_1_every_raw_row_is_counted_and_the_counts_match_what_can_be_read(big):
    job, rows, rejected = big["job"], big["rows"], big["rejected"]
    # 100 bad marks in the first file, plus 7 bad rows in the messy one.
    assert (job["rows_received"], job["rows_loaded"], job["rows_rejected"]) == (BIG + 9, BIG - 100 + 2, 107)
    assert job["rows_received"] == job["rows_loaded"] + job["rows_rejected"]
    assert len(rows) == job["rows_loaded"]  # walking every page gives exactly the loaded rows
    rejected_rows = {(i["source_file"], i["source_row"]) for i in rejected}
    assert len(rejected_rows) == job["rows_rejected"]  # every rejected row is listed
    assert len(rejected) == job["rows_rejected"] + 1  # one row had two bad values: both recorded
    assert Counter(i["reason"] for i in rejected) == {"cannot_convert": 103, "duplicate_id": 2, "empty_not_allowed": 3}


def test_2_every_raw_row_ends_up_loaded_or_rejected_exactly_once(big):
    loaded = {(r["source_file"], r["source_row"]) for r in big["rows"]}
    rejected = {(i["source_file"], i["source_row"]) for i in big["rejected"]}
    assert len(loaded) == len(big["rows"])  # no row loaded twice
    assert not loaded & rejected  # no row both loaded and rejected
    assert loaded | rejected == set(big["raw"])  # nothing lost, nothing invented


# --------------------------------------------------------------------------- 3 and 4: re-sent files and daily re-runs

def test_3_a_file_sent_twice_is_counted_once(conn, gv, dataset):
    rows = [{"Code": f"S{i}", "Marks": str(i % 90)} for i in range(1, 5001)]
    copy_raw(conn, GV, dataset, rows, "marks.csv")
    version = approved(gv, dataset, ID_MARKS)
    copy_raw(conn, GV, dataset, rows, "marks.csv")  # the school sends the very same file again
    job = built(gv, dataset, version)
    assert (job["rows_received"], job["rows_loaded"], job["rows_rejected"]) == (10_000, 5_000, 5_000)
    clean = exact_rows(gv, dataset, version)
    assert sum(r["marks"] for r in clean) == sum(int(r["Marks"]) for r in rows)  # the total is not doubled
    rejected = gv.pages(dataset, "rejected", version=version, limit=1000)
    assert {i["reason"] for i in rejected} == {"duplicate_id"} and len(rejected) == 5_000


def test_4_a_daily_rerun_adds_only_the_new_rows(conn, gv, dataset):
    day1 = [{"Code": f"S{i}", "Marks": "10"} for i in range(1, 10_001)]
    copy_raw(conn, GV, dataset, day1, "day1.csv")
    version = approved(gv, dataset, ID_MARKS)
    first = built(gv, dataset, version)
    assert first["rows_loaded"] == 10_000
    # Day 2: 5,000 new students, plus 100 rows that repeat students already loaded.
    day2 = [{"Code": f"T{i}", "Marks": "20"} for i in range(1, 5001)] + [{"Code": f"S{i}", "Marks": "99"}
                                                                          for i in range(1, 101)]
    copy_raw(conn, GV, dataset, day2, "day2.csv")
    # Checking the same design again now flags the repeated students, as it should; the version
    # already approved is simply rebuilt, and the repeats are rejected at build.
    recheck = gv.suggest(dataset, ID_MARKS)
    assert recheck["decision"] == "needs_review"
    assert [(c["check"], c["failed"]) for c in recheck["checks"] if not c["passed"]] == [("id_unique", 100)]
    second = built(gv, dataset, version)
    assert (second["rows_received"], second["rows_loaded"], second["rows_rejected"]) == (15_100, 15_000, 100)
    clean = exact_rows(gv, dataset, version)
    assert sum(r["marks"] for r in clean) == 10_000 * 10 + 5_000 * 20  # day 1's marks kept, not overwritten


# --------------------------------------------------------------------------- 5: two builds at once

def test_5_two_builds_of_one_version_at_the_same_moment_leave_one_clean_table(conn, gv, dataset):
    copy_raw(conn, GV, dataset, [{"Code": f"S{i}", "Marks": "1"} for i in range(1, 20_001)], "f.csv")
    version = approved(gv, dataset, ID_MARKS)
    start, jobs = threading.Barrier(2), []

    def build():
        start.wait()
        jobs.append(gv.build(dataset, version, timeout=120))

    threads = [threading.Thread(target=build) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert [j["status"] for j in jobs] == ["succeeded", "succeeded"]
    assert all(j["rows_loaded"] == 20_000 for j in jobs)
    clean = exact_rows(gv, dataset, version)
    assert len(clean) == 20_000 and len({r["student_id"] for r in clean}) == 20_000  # no duplicates


# --------------------------------------------------------------------------- 6 and 7: exact amounts

def test_6_ten_thousand_small_amounts_add_up_exactly(conn, gv, dataset):
    copy_raw(conn, GV, dataset, [{"Code": f"S{i}", "Fee": "0.10"} for i in range(1, 10_001)], "fees.csv")
    version = approved(gv, dataset, [col("Code", "student_id", pid=True), col("Fee", "marks", "decimal")])
    built(gv, dataset, version)
    clean = exact_rows(gv, dataset, version)
    assert sum(r["marks"] for r in clean) == Decimal("1000.00")  # exact
    running_total = 0.0
    for _ in range(10_000):
        running_total += 0.10  # what adding up floats one by one would give
    assert running_total != 1000.0  # 1000.0000000001588


def test_7_widening_integer_marks_to_decimal_keeps_every_students_total(conn, gv, dataset):
    # 2,000 students x 10 subjects, then term 2 adds half marks: the brief's own example.
    rows = [{"Roll": f"S{s}", "Subject": f"Sub{j}", "Marks": str((s * 7 + j) % 101)}
            for s in range(1, 2001) for j in range(10)]
    copy_raw(conn, GV, dataset, rows, "term1.csv")
    roll, subject = col("Roll", "student_id", pid=True), col("Subject", "subject", pid=True)
    v1 = approved(gv, dataset, [roll, subject, col("Marks", "marks", "integer")])
    v2 = gv.suggest(dataset, [roll, subject, col("Marks", "marks", "decimal")])
    assert (v2["decision"], v2["change_type"], v2["version"]) == ("approved", "type_widened", v1 + 1)
    built(gv, dataset, v1)
    built(gv, dataset, v2["version"])

    def totals(version):
        out = Counter()
        for r in exact_rows(gv, dataset, version):
            out[r["student_id"]] += Decimal(r["marks"])
        return out

    before, after = totals(v1), totals(v2["version"])
    assert len(before) == 2000 and before == after  # every student's total is the same in both versions


# --------------------------------------------------------------------------- 8: one hidden duplicate in a big join

def test_8_one_duplicate_student_among_two_thousand_makes_the_join_unsafe(conn, gv, dataset):
    marks_ds, clean_ds, dup_ds = f"{dataset}_m", f"{dataset}_c", f"{dataset}_d"
    copy_raw(conn, GV, marks_ds, [{"Roll": f"S{s}", "Subject": f"Sub{j}"} for s in range(1, 2001) for j in range(3)],
             "marks.csv")
    students = [{"Roll": f"S{s}", "Section": "A"} for s in range(1, 2001)]
    copy_raw(conn, GV, clean_ds, students, "students.csv")
    copy_raw(conn, GV, dup_ds, students + [{"Roll": "S1234", "Section": "B"}], "students.csv")  # listed twice
    student_cols = [col("Roll", "student_id", pid=True), col("Section", "section", pid=True)]
    built(gv, marks_ds, approved(gv, marks_ds, [col("Roll", "student_id", pid=True),
                                                col("Subject", "subject", pid=True)]))
    built(gv, clean_ds, approved(gv, clean_ds, student_cols))
    built(gv, dup_ds, approved(gv, dup_ds, student_cols))

    def join(right):
        r = gv.post("/joins/check", {"left": {"dataset": marks_ds, "column": "student_id"},
                                     "right": {"dataset": right, "column": "student_id"}})
        assert r.status_code == 200, r.text
        return r.json()

    safe, unsafe = join(clean_ds), join(dup_ds)
    assert (safe["kind"], safe["double_counts"], safe["decision"]) == ("many_to_one", False, "safe")
    assert (unsafe["right_unique"], unsafe["double_counts"], unsafe["decision"]) == (False, True, "unsafe")
    assert unsafe["match_rate"] == 1.0  # everything matches, and it's still unsafe: one student counts twice


# --------------------------------------------------------------------------- 9: reading while a rebuild swaps in

def test_9_paging_through_a_rebuild_never_misses_or_repeats_a_row(conn, gv, dataset):
    copy_raw(conn, GV, dataset, [{"Code": f"S{i}", "Marks": "1"} for i in range(1, 30_001)], "a.csv")
    version = approved(gv, dataset, ID_MARKS)
    built(gv, dataset, version)
    seen, cursor, page_no = [], None, 0
    while True:
        params = {"version": version, "limit": 1000, **({"cursor": cursor} if cursor else {})}
        body = gv.get(f"/datasets/{dataset}/rows", params=params).json()
        seen += [(r["source_file"], r["source_row"]) for r in body["rows"]]
        page_no += 1
        if page_no == 10:  # a third of the way through, a new file arrives and the version is rebuilt
            copy_raw(conn, GV, dataset, [{"Code": f"T{i}", "Marks": "2"} for i in range(1, 501)], "z.csv")
            built(gv, dataset, version)
        cursor = body["next_cursor"]
        if not cursor:
            break
    assert len(seen) == len(set(seen))  # no row twice
    assert {("a.csv", i) for i in range(1, 30_001)} <= set(seen)  # no row missed
    assert len(seen) == 30_500  # and the rest of the walk came from the new build, new file included


# --------------------------------------------------------------------------- 10: two school groups, same names, same ids

def test_10_two_groups_with_the_same_dataset_name_and_ids_never_mix(conn, client, dataset):
    gv, sr = Api(client, GV), Api(client, SR)
    copy_raw(conn, GV, dataset, [{"Code": f"S{i}", "Marks": "10"} for i in range(1, 3001)], "f.csv")
    copy_raw(conn, SR, dataset, [{"Code": f"S{i}", "Marks": "90"} for i in range(1, 1001)], "f.csv")
    gv_job = built(gv, dataset, approved(gv, dataset, ID_MARKS))
    sr_job = built(sr, dataset, approved(sr, dataset, ID_MARKS))
    assert (gv_job["rows_loaded"], sr_job["rows_loaded"]) == (3000, 1000)
    gv_rows, sr_rows = exact_rows(gv, dataset), exact_rows(sr, dataset)
    assert {r["marks"] for r in gv_rows} == {10} and {r["marks"] for r in sr_rows} == {90}
    side = {"dataset": dataset, "column": "student_id"}
    gv_join = gv.post("/joins/check", {"left": side, "right": side}).json()
    assert (gv_join["left_rows"], gv_join["right_rows"], gv_join["kind"]) == (3000, 3000, "one_to_one")
    assert gv.get(f"/jobs/{sr_job['job_id']}").status_code == 404  # and not even the other group's job
