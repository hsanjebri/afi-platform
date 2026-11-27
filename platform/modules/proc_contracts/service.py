"""Storage for proc_contracts: PostgreSQL (schema proc_contracts) or clean JSON files."""
import json
from pathlib import Path

from sqlalchemy import (
    JSON, Boolean, Column, DateTime, Engine, Float, Integer, MetaData, String, Table, Text,
    delete, insert, select,
)
from sqlalchemy.dialects.postgresql import JSONB

from kernel.config import get_settings
from kernel.db import ensure_schema, get_engine
from modules.proc_contracts.contract import PlanItem, TenderLot

SCHEMA = "proc_contracts"
metadata = MetaData(schema=SCHEMA)

_DATES = ("plan_month", "tuneps_insertion", "opening", "sent_for_evaluation", "evaluation_report",
          "commission_submission", "board_date", "signature_date", "registration_date",
          "j60", "j90", "j120", "j120_minus_45")
_TEXTS = ("lot", "reference", "kind", "nature", "commission_number", "commission_opinion",
          "board_number", "board_opinion", "awardee", "status")

tender_lots = Table(
    "tender_lots", metadata,
    Column("id", String(16), primary_key=True),
    Column("n", Integer, nullable=False, index=True),
    Column("lot_index", Integer),
    Column("row", Integer),
    Column("object", Text),
    Column("contract_days", Integer),
    Column("amount_tnd", Float),
    Column("evaluation_days", Integer),
    Column("days_left_to_j120", Integer),
    Column("dg_authorization_needed", Boolean),
    Column("board_after_j120", Boolean, nullable=False, default=False),
    *[Column(c, DateTime) for c in _DATES],
    *[Column(c, Text) for c in _TEXTS],
)

plan_items = Table(
    "plan_items", metadata,
    Column("id", String(32), primary_key=True),
    Column("n", Integer, nullable=False),
    Column("kind", String(16), nullable=False),
    Column("object", Text, nullable=False),
    Column("estimated_cost_kdt", Float),
    Column("duration_days", Integer),
    Column("method", Text),
    Column("procedure", Text),
    Column("funding", Text),
    Column("planned", JSON().with_variant(JSONB(), "postgresql")),
)


class SqlRepository:
    def __init__(self, engine: Engine | None = None):
        self.engine = engine or get_engine()

    def create(self) -> None:
        ensure_schema(self.engine, SCHEMA)
        metadata.create_all(self.engine)

    def replace_all(self, lots: list[TenderLot], plan: list[PlanItem]) -> dict[str, int]:
        self.create()
        with self.engine.begin() as conn:
            conn.execute(delete(tender_lots))
            conn.execute(delete(plan_items))
            if lots:
                conn.execute(insert(tender_lots), [t.model_dump() for t in lots])
            if plan:
                conn.execute(insert(plan_items), [p.model_dump() for p in plan])
        return {"tender_lots": len(lots), "plan_items": len(plan)}

    def list_lots(self) -> list[TenderLot]:
        with self.engine.connect() as conn:
            rows = conn.execute(select(tender_lots).order_by(tender_lots.c.row)).mappings()
            return [TenderLot(**r) for r in rows]

    def list_plan(self) -> list[PlanItem]:
        with self.engine.connect() as conn:
            rows = conn.execute(select(plan_items).order_by(plan_items.c.id)).mappings()
            return [PlanItem(**r) for r in rows]


class JsonRepository:
    """Read-only, straight from data/rassed/clean (tests, demo without Docker)."""

    def __init__(self, clean_dir: Path | None = None):
        self.clean_dir = clean_dir or get_settings().clean_dir

    def list_lots(self) -> list[TenderLot]:
        rows = json.loads((self.clean_dir / "tenders_2026.json").read_text(encoding="utf-8"))
        return TenderLot.from_clean_rows(rows)

    def list_plan(self) -> list[PlanItem]:
        data = json.loads((self.clean_dir / "plan_2026.json").read_text(encoding="utf-8"))
        return PlanItem.from_clean(data)


def repository() -> SqlRepository | JsonRepository:
    return JsonRepository() if get_settings().tender_source == "json" else SqlRepository()
