import importlib.util
import unittest
from pathlib import Path
from uuid import uuid4

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db.base import Base
from app.modules.investigations.confidence import score_confidence
from app.modules.investigations.models import Finding
from app.modules.investigations.schemas import ConfidenceDetailResponse
from app.modules.investigations.verdict_policy import EvidenceSignal

MIGRATION = Path(__file__).parents[1] / "migrations/versions/0024_finding_confidence_detail.py"


def _load_migration():
    spec = importlib.util.spec_from_file_location("m0024", MIGRATION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ConfidencePersistenceTests(unittest.TestCase):
    def test_detail_round_trips_through_finding_json_column(self) -> None:
        engine = create_engine("sqlite+pysqlite:///:memory:")
        Base.metadata.create_all(engine)
        detail = score_confidence(
            "SETTLED_FACT",
            "SUPPORTED",
            [
                EvidenceSignal("a", "SUPPORTS", "PRIMARY", "g1", authority_fits_claim=True),
                EvidenceSignal("b", "SUPPORTS", "PRIMARY", "g2", authority_fits_claim=True),
            ],
        ).to_dict()
        with Session(engine) as session:
            columns = {c.name for c in Finding.__table__.columns}
            self.assertIn("confidence_detail", columns)
            self.assertTrue(Finding.__table__.c.confidence_detail.nullable)
            finding = Finding(
                investigation_id=uuid4(),
                claim_id=uuid4(),
                status="SUPPORTED",
                statement="s",
                confidence_detail=detail,
            )
            legacy = Finding(
                investigation_id=uuid4(), claim_id=uuid4(), status="SUPPORTED", statement="s"
            )
            session.add_all([finding, legacy])
            session.flush()
            session.expire_all()
            self.assertEqual(finding.confidence_detail, detail)
            self.assertIsNone(legacy.confidence_detail)
        parsed = ConfidenceDetailResponse.model_validate(detail)
        self.assertEqual(parsed.score, detail["score"])
        self.assertEqual(parsed.drivers[0].group, "g1")

    def test_response_model_accepts_null_score(self) -> None:
        payload = score_confidence("X", "INSUFFICIENT_EVIDENCE", []).to_dict()
        self.assertIsNone(ConfidenceDetailResponse.model_validate(payload).score)
        self.assertEqual(ConfidenceDetailResponse().method, "logodds-v1")

    def test_migration_adds_and_removes_nullable_column_on_throwaway_db(self) -> None:
        migration = _load_migration()
        self.assertEqual(migration.revision, "0024_finding_confidence_detail")
        self.assertEqual(migration.down_revision, "0023_case_graph")
        engine = create_engine("sqlite+pysqlite:///:memory:")
        with engine.begin() as connection:
            connection.execute(
                sa.text("create table findings (id integer primary key, status text)")
            )
            connection.execute(sa.text("insert into findings (status) values ('SUPPORTED')"))
            with Operations.context(MigrationContext.configure(connection)):
                migration.upgrade()
            names = [c["name"] for c in sa.inspect(connection).get_columns("findings")]
            self.assertIn("confidence_detail", names)
            self.assertIsNone(
                connection.execute(sa.text("select confidence_detail from findings")).scalar()
            )
            with Operations.context(MigrationContext.configure(connection)):
                migration.downgrade()
            names = [c["name"] for c in sa.inspect(connection).get_columns("findings")]
            self.assertNotIn("confidence_detail", names)


if __name__ == "__main__":
    unittest.main()
