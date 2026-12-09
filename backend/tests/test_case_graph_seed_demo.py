"""The demo seeding script: safety checks, dry run, and the graph it produces."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from uuid import uuid4

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.modules.accounts import models as account_models  # noqa: F401
from app.modules.case_graph import service
from app.modules.conversations import models as conversation_models  # noqa: F401
from app.modules.investigations import models

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "seed_demo_cases.py"
spec = importlib.util.spec_from_file_location("seed_demo_cases", SCRIPT)
seed_demo = importlib.util.module_from_spec(spec)
spec.loader.exec_module(seed_demo)

REMOTE = "postgresql+psycopg://u:secret@db.example.com/prod"


def run(*extra, url=REMOTE):
    return seed_demo.main(["--database-url", url, "--owner-id", str(uuid4()), *extra])


def test_refuses_non_local_database(capsys):
    assert run() == 2
    err = capsys.readouterr().err
    assert "Refusing" in err and "secret" not in err
    assert run("--dry-run") == 2  # even a dry run does not pretend a remote host is fine


def test_local_hosts_are_recognised():
    assert seed_demo.is_local("postgresql+psycopg://u:p@localhost/db")
    assert seed_demo.is_local("postgresql+psycopg://u:p@127.0.0.1:5433/db")
    assert not seed_demo.is_local("postgresql+psycopg://u:p@localhost.evil.com/db")
    assert not seed_demo.is_local("postgresql+psycopg://u:p@10.0.0.5/db")
    assert not seed_demo.is_local("sqlite://")


def test_dry_run_writes_nothing_and_hides_password(capsys):
    url = "postgresql+psycopg://u:secret@localhost/none"
    assert run("--dry-run", url=url) == 0
    out = capsys.readouterr().out
    assert "Dry run" in out and "secret" not in out
    assert out.count("[related]") == 4 and out.count("[unrelated]") == 2


def test_override_flag_allows_remote_dry_run(capsys):
    assert run("--dry-run", "--i-know-this-is-not-production") == 0


def test_seed_makes_one_cluster_a_burst_and_is_marked_demo():
    engine = create_engine(
        "sqlite+pysqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    owner, other = uuid4(), uuid4()
    with Session(engine) as s:
        assert len(seed_demo.seed(s, owner)) == 6
        assert seed_demo.seed(s, owner) == []  # idempotent
        s.commit()
        assert s.scalar(select(func.count()).select_from(models.Investigation)) == 6
        assert all(
            sub.source_metadata["demo"] is True for sub in s.scalars(select(models.Submission))
        )
        service.rebuild(s, owner)
        body = service.graph(s, owner)
        assert [c["size"] for c in body["clusters"]] == [4]
        assert body["bursts"] and body["bursts"][0]["count"] >= 3
        assert service.graph(s, other)["nodes"] == []  # nothing leaks to another account
