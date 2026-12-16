import pytest
from psycopg import errors

from tests.db.helpers import insert_version


def test_a_saved_version_cannot_be_updated(conn, dataset):
    vid = insert_version(conn, "green_valley", dataset, 1)
    with pytest.raises(errors.RaiseException, match="immutable"):
        conn.execute("UPDATE schema_versions SET change_type = 'other' WHERE id = %s", (vid,))


def test_a_saved_version_cannot_be_deleted(conn, dataset):
    vid = insert_version(conn, "green_valley", dataset, 1)
    with pytest.raises(errors.RaiseException, match="immutable"):
        conn.execute("DELETE FROM schema_versions WHERE id = %s", (vid,))


def test_versions_cannot_be_truncated(conn, dataset):
    insert_version(conn, "green_valley", dataset, 1)
    with pytest.raises(errors.RaiseException, match="immutable"):
        conn.execute("TRUNCATE schema_versions CASCADE")


def test_new_versions_can_still_be_added(conn, dataset):
    insert_version(conn, "green_valley", dataset, 1)
    insert_version(conn, "green_valley", dataset, 2)
    (n,) = conn.execute("SELECT count(*) FROM schema_versions WHERE dataset = %s", (dataset,)).fetchone()
    assert n == 2
