"""Purchases keeps a COPY of rgf-core's shared gate (the two services never import each other's code). The copy must
stay identical apart from its first docstring line, and must count against the same shared budget."""

from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError

from app.zoho_gate import SharedGate, ZohoBudgetExhausted

from .conftest import GATE_DB

HERE = Path(__file__).resolve().parent.parent / "app" / "zoho_gate.py"
CORE = Path(__file__).resolve().parents[2] / "core" / "app" / "zoho_gate.py"


def body(p: Path) -> str:
    text_ = p.read_text()
    return text_[text_.index("Shared Zoho rate limiter: one budget") :]


def test_the_copy_matches_core():
    if not CORE.exists():
        pytest.skip("core/ not present")
    assert body(HERE) == body(CORE), (
        "purchases/app/zoho_gate.py and core/app/zoho_gate.py must be kept in step"
    )


def test_purchases_daily_cap_and_routine_priority():
    eng = create_engine(GATE_DB, future=True)
    try:
        with eng.begin() as conn:
            conn.execute(text("drop table if exists zoho_budget, zoho_limits"))
    except OperationalError as exc:
        pytest.skip(f"gate database not available: {exc}")
    g = SharedGate(GATE_DB, org_id="826683343", service="purchases", minute_limit=30, day_limit=3, engine=eng)
    for _ in range(3):
        g.wait("routine")
    with pytest.raises(ZohoBudgetExhausted, match="this service"):
        g.wait("essential")
    eng.dispose()
