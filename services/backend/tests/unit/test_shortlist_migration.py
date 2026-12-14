from pathlib import Path

from app.db.database import MIGRATIONS_DIR, Database


def test_migration_preserves_existing_job_children_and_legacy_limit(tmp_path: Path) -> None:
    db = Database(tmp_path / "jobs.db")
    (tmp_path / "0001_initial.sql").write_bytes((MIGRATIONS_DIR / "0001_initial.sql").read_bytes())
    db.migrate(tmp_path)
    with db.write() as conn:
        conn.execute(
            "INSERT INTO analysis_jobs (job_id, job_token_digest, status, current_batch_start, current_batch_end, "
            "next_candidate_index, total_candidates, created_at, expires_at) "
            "VALUES ('old', 'digest', 'processing', 1, 10, 11, 50, 'now', 'later')"
        )
        conn.execute("INSERT INTO analysis_job_candidates VALUES ('old','bid',1,0.9,'queued',NULL,NULL)")
        conn.execute(
            "INSERT INTO push_targets (target_id, platform, token_hmac, expires_at, created_at) VALUES ('t','ios','h','later','now')"
        )
        conn.execute("INSERT INTO job_push_targets VALUES ('old', 't', NULL)")
    assert "0002_analysis_shortlist" in db.migrate()
    assert not db.migrate()
    with db.read() as conn:
        assert tuple(
            conn.execute("SELECT job_token_digest, max_candidates FROM analysis_jobs").fetchone()
        ) == ("digest", 30)
        assert conn.execute("SELECT bid_number FROM analysis_job_candidates").fetchone()[0] == "bid"
        assert conn.execute("SELECT target_id FROM job_push_targets").fetchone()[0] == "t"
        assert not conn.execute("PRAGMA foreign_key_check").fetchall()
    db.close()
