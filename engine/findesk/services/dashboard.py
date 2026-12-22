"""Indicadores do painel calculados exclusivamente a partir de dados reais do ambiente ativo."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from findesk.core.errors import ValidationError
from findesk.storage.db import Database


def _range(period: str, start: str | None, end: str | None, today: date) -> tuple[date, date]:
    if period == "today":
        return today, today
    if period == "7d":
        return today - timedelta(days=6), today
    if period == "30d":
        return today - timedelta(days=29), today
    if period == "month":
        return today.replace(day=1), today
    if period == "prev_month":
        last = today.replace(day=1) - timedelta(days=1)
        return last.replace(day=1), last
    if period == "all":
        return date(2000, 1, 1), today
    if period == "custom":
        try:
            s, e = date.fromisoformat(start or ""), date.fromisoformat(end or "")
        except ValueError as exc:
            raise ValidationError("Período personalizado inválido.", code="invalid_period") from exc
        if e < s or (e - s).days > 3660:
            raise ValidationError("Período personalizado inválido.", code="invalid_period")
        return s, e
    raise ValidationError("Período inválido.", code="invalid_period")


def _local_offset_minutes() -> int:
    off = datetime.now().astimezone().utcoffset()
    return int(off.total_seconds() // 60) if off else 0


def _utc_bounds(s: date, e: date, offset_min: int) -> tuple[str, str]:
    """Dias LOCAIS [s, e] → limites UTC no mesmo formato ISO gravado no banco."""

    def at(d: date) -> str:
        return (datetime.combine(d, time()) - timedelta(minutes=offset_min)).replace(tzinfo=UTC).isoformat()

    return at(s), at(e + timedelta(days=1))


def _local_day(created_at: str, offset_min: int) -> str:
    return (datetime.fromisoformat(created_at) + timedelta(minutes=offset_min)).date().isoformat()


def _metrics(db: Database, s: date, e: date, offset_min: int) -> dict[str, Any]:
    lo, hi = _utc_bounds(s, e, offset_min)
    files = db.query_one("SELECT COUNT(*) n FROM datasets WHERE imported_at >= ? AND imported_at < ?", (lo, hi))
    runs = db.query("SELECT summary_json FROM recon_runs WHERE status='completed' AND created_at >= ? AND created_at < ?", (lo, hi))
    exports = db.query_one("SELECT COUNT(*) n FROM exports WHERE created_at >= ? AND created_at < ?", (lo, hi))
    m = {
        "files": files["n"] if files else 0,
        "runs": len(runs),
        "records": 0,
        "reconciled_cents": 0,
        "divergent_groups": 0,
        "open_groups": 0,
        "reports": exports["n"] if exports else 0,
    }
    for r in runs:
        sm = json.loads(r["summary_json"])
        m["records"] += sm.get("left_records", 0) + sm.get("right_records", 0)
        m["reconciled_cents"] += sm.get("reconciled_cents", 0)
        m["divergent_groups"] += sm.get("divergent_groups", 0)
        m["open_groups"] += sm.get("open_groups", 0)
    return m


def summary(
    db: Database,
    period: str = "30d",
    start: str | None = None,
    end: str | None = None,
    today: date | None = None,
    tz_offset_minutes: int | None = None,
) -> dict[str, Any]:
    """Períodos em dias do fuso LOCAL do usuário (datas gravadas em UTC)."""
    offset = _local_offset_minutes() if tz_offset_minutes is None else tz_offset_minutes
    today = today or (datetime.now(UTC) + timedelta(minutes=offset)).date()
    s, e = _range(period, start, end, today)
    current = _metrics(db, s, e, offset)
    span = (e - s).days + 1
    previous = _metrics(db, s - timedelta(days=span), s - timedelta(days=1), offset) if period != "all" else None

    lo, hi = _utc_bounds(s, e, offset)
    series_rows = db.query(
        """SELECT created_at, summary_json FROM recon_runs
           WHERE status='completed' AND created_at >= ? AND created_at < ? ORDER BY created_at""",
        (lo, hi),
    )
    series: dict[str, dict[str, int]] = {}
    distribution: dict[str, int] = {}
    for r in series_rows:
        sm = json.loads(r["summary_json"])
        day = series.setdefault(_local_day(r["created_at"], offset), {"reconciled": 0, "divergent": 0, "open": 0, "reconciled_cents": 0})
        day["reconciled"] += sm.get("reconciled_groups", 0)
        day["divergent"] += sm.get("divergent_groups", 0)
        day["open"] += sm.get("open_groups", 0)
        day["reconciled_cents"] += sm.get("reconciled_cents", 0)
        for st, v in sm.get("by_status", {}).items():
            distribution[st] = distribution.get(st, 0) + v.get("groups", 0)

    totals = db.query_one("SELECT (SELECT COUNT(*) FROM datasets) d, (SELECT COUNT(*) FROM recon_runs) r")
    recent_files = [
        dict(r) for r in db.query("SELECT id, name, source_name, row_count, imported_at FROM datasets ORDER BY id DESC LIMIT 5")
    ]
    running = db.query_one("SELECT COUNT(*) n FROM operations WHERE status='running'")
    return {
        "period": {"key": period, "start": s.isoformat(), "end": e.isoformat()},
        "current": current,
        "previous": previous,
        "series": [{"date": d, **v} for d, v in sorted(series.items())],
        "distribution": distribution,
        "recent_operations": history(db, limit=8)["items"],
        "recent_files": recent_files,
        "has_any_data": bool(totals and (totals["d"] or totals["r"])),
        "running_operations": running["n"] if running else 0,
    }


def history(db: Database, *, kind: str | None = None, offset: int = 0, limit: int = 50) -> dict[str, Any]:
    params: list[Any] = []
    where = ""
    if kind:
        where = "WHERE kind = ?"
        params.append(kind)
    total = db.query_one(f"SELECT COUNT(*) n FROM operations {where}", tuple(params))  # noqa: S608
    rows = db.query(
        f"SELECT * FROM operations {where} ORDER BY id DESC LIMIT ? OFFSET ?",  # noqa: S608
        (*params, min(max(limit, 1), 500), max(offset, 0)),
    )
    return {
        "total": total["n"] if total else 0,
        "items": [
            {
                "id": r["id"],
                "kind": r["kind"],
                "title": r["title"],
                "status": r["status"],
                "ref_id": r["ref_id"],
                "detail": json.loads(r["detail_json"]),
                "started_at": r["started_at"],
                "finished_at": r["finished_at"],
            }
            for r in rows
        ],
    }


def list_exports(db: Database, limit: int = 200) -> list[dict[str, Any]]:
    rows = db.query(
        """SELECT e.id, e.run_id, r.name AS run_name, e.kind, e.file_name, e.byte_size, e.created_at
           FROM exports e LEFT JOIN recon_runs r ON r.id = e.run_id ORDER BY e.id DESC LIMIT ?""",
        (min(max(limit, 1), 1000),),
    )
    return [dict(r) for r in rows]
