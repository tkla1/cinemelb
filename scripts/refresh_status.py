#!/usr/bin/env python3
"""Refresh pipeline status: retry list, coverage gate, committed heartbeat.

Stdlib only: the workflow's ``record`` job runs this with the runner's
system ``python3``, without uv or third-party packages.

Subcommands:
  failures  list active venues whose newest run row failed
  gate      write status.json; exit 2 on a coverage/baseline failure
  record    merge status.json into data/refresh-status.json
"""

from __future__ import annotations

import argparse
import json
from contextlib import closing
import re
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
MELBOURNE = ZoneInfo("Australia/Melbourne")
_QS = re.compile(r"\?[^\s]*")


def _parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    v = value.strip()
    if v.endswith("Z"):
        v = v[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(v)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _iso(dt: datetime | None = None) -> str:
    value = dt or datetime.now(timezone.utc)
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _today() -> str:
    return datetime.now(MELBOURNE).date().isoformat()


def _registry(path: str | None) -> list[dict]:
    p = Path(path) if path else ROOT / "data" / "cinemas.json"
    rows = json.loads(p.read_text(encoding="utf-8"))
    return [r for r in rows if r.get("active", True)]


def _connect(db: str | None) -> sqlite3.Connection:
    p = Path(db) if db else ROOT / "data" / "cinemelb.sqlite3"
    conn = sqlite3.connect(p)
    conn.row_factory = sqlite3.Row
    return conn


def _has_run_id(conn: sqlite3.Connection) -> bool:
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(scrape_runs)")}
    return "run_id" in cols


def _sanitise(text: str, limit: int = 160) -> str:
    text = _QS.sub("", text or "")
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit]


def _error_class(detail: str) -> str:
    head = (_QS.sub("", detail or "")).strip().split(":", 1)[0].strip()
    if not head or len(head) > 60:
        return "Error"
    return head


def _rows_since(conn: sqlite3.Connection, since: datetime) -> dict[str, sqlite3.Row]:
    """Newest scrape_runs row at/after ``since`` per cinema_id."""
    out: dict[str, sqlite3.Row] = {}
    rows = conn.execute("SELECT * FROM scrape_runs ORDER BY id").fetchall()
    for row in rows:
        dt = _parse_dt(row["started_at"]) or _parse_dt(row["finished_at"])
        if dt is None or dt < since:
            continue
        cid = row["cinema_id"]
        if cid not in out or row["id"] > out[cid]["id"]:
            out[cid] = row
    return out


def cmd_failures(args: argparse.Namespace) -> int:
    since = _parse_dt(args.since)
    if since is None:
        print("invalid --since", file=sys.stderr)
        return 2
    active = [r["id"] for r in _registry(args.registry)]
    with closing(_connect(args.db)) as conn:
        newest = _rows_since(conn, since)
    failed = [cid for cid in active if cid in newest and not newest[cid]["ok"]]
    Path(args.out).write_text("".join(f"{cid}\n" for cid in failed), encoding="utf-8")
    print(f"{len(failed)} failed venue(s)")
    return 0


def _venue_metrics(conn: sqlite3.Connection, cid: str) -> dict:
    today = _today()
    rows = conn.execute(
        "SELECT local_date, COUNT(*) AS n FROM screenings "
        "WHERE cinema_id=? AND local_date>=? GROUP BY local_date ORDER BY local_date",
        (cid, today),
    ).fetchall()
    dates = {r["local_date"]: int(r["n"]) for r in rows}
    total = sum(dates.values())
    return {
        "future_count": total,
        "dates": dates,
        "last_future_date": max(dates) if dates else None,
    }


def _last_ok(conn: sqlite3.Connection, cid: str, has_run_id: bool) -> sqlite3.Row | None:
    sql = "SELECT * FROM scrape_runs WHERE cinema_id=? AND ok=1"
    if has_run_id:
        sql += " AND run_id IS NOT NULL AND run_id NOT LIKE 'dry-%'"
    sql += " ORDER BY id DESC LIMIT 1"
    return conn.execute(sql, (cid,)).fetchone()


def _groups(conn: sqlite3.Connection, has_run_id: bool) -> list[tuple[str, int, dict[str, bool]]]:
    """Workflow run groups ordered by MIN(id), excluding dry- groups."""
    if not has_run_id:
        return []
    rows = conn.execute(
        "SELECT id, run_id, cinema_id, ok FROM scrape_runs "
        "WHERE run_id IS NOT NULL ORDER BY id"
    ).fetchall()
    order: list[str] = []
    grouped: dict[str, dict] = {}
    for r in rows:
        rid = r["run_id"]
        if rid.startswith("dry-"):
            continue
        if rid not in grouped:
            grouped[rid] = {"min_id": r["id"], "venues": {}}
            order.append(rid)
        # any ok=1 row for the venue in the group makes the group a success
        grouped[rid]["venues"][r["cinema_id"]] = (
            grouped[rid]["venues"].get(r["cinema_id"], False) or bool(r["ok"])
        )
    groups = [(rid, grouped[rid]["min_id"], grouped[rid]["venues"]) for rid in order]
    groups.sort(key=lambda g: g[1])
    return groups


def _streaks(groups: list[tuple[str, int, dict[str, bool]]]) -> dict[str, int]:
    out: dict[str, int] = {}
    for _rid, _mid, venues in groups:
        for cid, ok in venues.items():
            out[cid] = 0 if ok else out.get(cid, 0) + 1
    return out


def _row_value(row: sqlite3.Row, key: str):
    """Read an optional column from a row (older test databases lack it)."""
    try:
        return row[key]
    except (IndexError, KeyError):
        return None


def _baseline_changes(
    prev_dates: dict, cur_dates: dict, today: str,
    covered_through: str | None = None,
) -> tuple[list[str], bool]:
    """Dates lost since the baseline and whether the programme shrank.

    Today is excluded: its remaining sessions expire through the day, so a
    later run legitimately has fewer of them than an earlier baseline. A
    fallback feed with a shorter published horizon (Flicks covers 14 days)
    cannot be held against baseline dates beyond that horizon: those dates
    were not in the source's window, not cancelled by the venue.
    """
    common = [
        d for d in prev_dates
        if d > today and int(prev_dates[d]) > 0
        and (not covered_through or d <= covered_through)
    ]
    lost = [d for d in common if cur_dates.get(d, 0) == 0]
    prev_sum = sum(int(prev_dates[d]) for d in common)
    cur_sum = sum(int(cur_dates.get(d, 0)) for d in common)
    shrank = prev_sum > 0 and (prev_sum - cur_sum) >= 10 and cur_sum <= 0.6 * prev_sum
    return lost, shrank


def cmd_gate(args: argparse.Namespace) -> int:
    since = _parse_dt(args.since)
    if since is None:
        print("invalid --since", file=sys.stderr)
        return 2
    rows = _registry(args.registry)
    active = [r["id"] for r in rows]
    seasonal = {r["id"] for r in rows if r.get("seasonal")}
    previous = {}
    if args.previous and Path(args.previous).exists():
        try:
            previous = json.loads(Path(args.previous).read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            previous = {}
    prev_venues = previous.get("venues") or {}
    retried = []
    if args.retried and Path(args.retried).exists():
        retried = [ln.strip() for ln in Path(args.retried).read_text(encoding="utf-8").splitlines() if ln.strip()]
    retried_set = set(retried)

    now = datetime.now(timezone.utc)
    with closing(_connect(args.db)) as conn:
        has_run_id = _has_run_id(conn)
        newest = _rows_since(conn, since)
        groups = _groups(conn, has_run_id) if not args.dry else []
        streaks = _streaks(groups)
        store_screenings = int(conn.execute("SELECT COUNT(*) FROM screenings").fetchone()[0])
        future_screenings = int(conn.execute(
            "SELECT COUNT(*) FROM screenings WHERE local_date>=?", (_today(),)
        ).fetchone()[0])

        current_run_ids = {str(r["run_id"] or "") for r in newest.values()}
        dry = bool(args.dry) or (bool(current_run_ids) and all(x.startswith("dry-") for x in current_run_ids))

        venues: dict[str, dict] = {}
        stale: list[str] = []
        missing: list[str] = []
        ok_empty: list[str] = []
        emptied: list[str] = []
        shrunk: list[str] = []
        partial: list[str] = []
        aged: list[str] = []
        new: list[str] = []
        failed_adapters: list[dict] = []
        run_screenings = 0
        venues_attempted = 0
        venues_ok = 0

        for cid in active:
            row = newest.get(cid)
            m = _venue_metrics(conn, cid)
            last_ok = _last_ok(conn, cid, has_run_id)
            last_ok_at = _iso(_parse_dt(last_ok["finished_at"]) or _parse_dt(last_ok["started_at"])) if last_ok else None
            attempted = row is not None
            ok = bool(row["ok"]) if attempted else False
            note = (row["detail"] if row is not None else "") or ""
            if attempted:
                venues_attempted += 1
                run_screenings += int(row["n_screenings"] or 0)
            if not attempted or (not ok and m["future_count"] == 0):
                missing.append(cid)
            if attempted and ok:
                venues_ok += 1
                if m["future_count"] == 0:
                    ok_empty.append(cid)
            if attempted and not ok and m["future_count"] > 0:
                stale.append(cid)
            if ok and "partial" in note.lower():
                partial.append(cid)
            if last_ok_at and (now - _parse_dt(last_ok_at)) > timedelta(days=7):
                aged.append(cid)
            if attempted and not ok:
                failed_adapters.append({
                    "id": cid,
                    "error_class": _error_class(note),
                    "reason": _sanitise(note),
                    "source": row["source"],
                })

            baseline = prev_venues.get(cid) if isinstance(prev_venues, dict) else None
            has_baseline = bool(baseline and baseline.get("dates"))
            if not dry and attempted and ok and not has_baseline:
                new.append(cid)
            covered = _row_value(row, "covered_through") if row is not None else None
            covered = str(covered) if covered else None
            if not dry and attempted and ok and has_baseline and cid not in seasonal:
                prev_dates = baseline.get("dates") or {}
                cur_dates = m["dates"]
                # Baseline dates that are still in the future must not vanish:
                # a date that had sessions and now has none is a lost programme.
                # A shorter fallback horizon only judges dates it covers.
                lost, shrank = _baseline_changes(
                    prev_dates, cur_dates, _today(), covered
                )
                if lost:
                    emptied.append(cid)
                if shrank:
                    shrunk.append(cid)

            venues[cid] = {
                "attempted": attempted,
                "ok": ok if attempted else False,
                "ok_empty": bool(attempted and ok and m["future_count"] == 0),
                "note": _sanitise(note),
                "first_attempt_failed": cid in retried_set,
                "future_count": m["future_count"],
                "dates": m["dates"],
                "last_ok_at": last_ok_at,
                "last_ok_count": int(last_ok["n_screenings"] or 0) if last_ok else 0,
                "last_future_date": m["last_future_date"],
                "covered_through": covered,
                "stale_streak": streaks.get(cid, 0),
                "seasonal": cid in seasonal,
            }

    active_count = len(active)
    forced = bool(args.force_failure)
    failed_reasons: list[str] = []
    if venues_attempted < active_count:
        failed_reasons.append("venues_attempted < venues_active")
    if missing:
        failed_reasons.append("venues_missing > 0")
    if run_screenings == 0:
        failed_reasons.append("run_screenings == 0")
    if emptied:
        failed_reasons.append("emptied programme")
    if forced:
        failed_reasons.append("forced failure (drill)")
    ok = not failed_reasons

    status = {
        "schema": 1,
        "generated_at": _iso(now),
        "since": _iso(since),
        "ok": ok,
        "reason": "; ".join(failed_reasons),
        "dry": dry,
        "retried": retried,
        "first_attempt_failed": [cid for cid in retried if cid in venues],
        "venues_active": active_count,
        "venues_attempted": venues_attempted,
        "venues_ok": venues_ok,
        "venues_stale": len(stale),
        "venues_missing": len(missing),
        "venues_ok_empty": len(ok_empty),
        "stale": stale,
        "missing": missing,
        "ok_empty": ok_empty,
        "emptied": emptied,
        "shrunk": shrunk,
        "partial": partial,
        "aged": aged,
        "new": new,
        "run_screenings": run_screenings,
        "store_screenings": store_screenings,
        "future_screenings": future_screenings,
        "failed_adapters": failed_adapters,
        "venues": venues,
    }
    Path(args.out).write_text(json.dumps(status, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"gate ok={ok} attempted={venues_attempted}/{active_count} "
          f"missing={len(missing)} emptied={len(emptied)} stale={len(stale)}")
    return 0 if ok else 2


def _load_prev(path: Path) -> dict:
    if path.exists():
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(doc, dict):
                return doc
        except (json.JSONDecodeError, OSError):
            pass
    return {}


def cmd_record(args: argparse.Namespace) -> int:
    src = Path(args.from_path)
    if not src.exists():
        status = {"schema": 1, "ok": False, "reason": "build produced no status"}
    else:
        try:
            status = json.loads(src.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            status = {"schema": 1, "ok": False, "reason": "build produced unreadable status"}
    ok_flag = args.ok == "true"
    deployed = args.deployed == "true"
    now = _parse_dt(args.now) or datetime.now(timezone.utc)
    out = Path(args.out)
    old = _load_prev(out)
    old_text = out.read_text(encoding="utf-8") if out.exists() else None

    prev_failures = int(old.get("consecutive_gate_failures") or 0)
    consecutive = 0 if ok_flag else prev_failures + 1

    doc = dict(old)
    doc["schema"] = 1
    doc["updated_at"] = _iso(now)
    doc["last_run_at"] = _iso(now)
    doc["ok"] = ok_flag
    doc["deploy_ok"] = deployed
    doc["consecutive_gate_failures"] = consecutive
    doc["dry"] = bool(status.get("dry", False))
    for key in ("reason", "venues_active", "venues_attempted", "venues_ok",
                "venues_stale", "venues_missing", "venues_ok_empty",
                "stale", "missing", "ok_empty", "emptied", "shrunk",
                "partial", "aged", "new", "run_screenings", "store_screenings",
                "future_screenings"):
        if key in status:
            doc[key] = status[key]

    venues = dict(old.get("venues") or {})
    status_venues = status.get("venues") or {}
    old_venues = old.get("venues") or {}
    for cid, cur in status_venues.items():
        base = dict(venues.get(cid) or {})
        base["stale_streak"] = int(cur.get("stale_streak") or 0)
        if deployed:
            base.update({
                "dates": cur.get("dates") or {},
                "last_ok_at": cur.get("last_ok_at"),
                "last_ok_count": cur.get("last_ok_count", 0),
                "last_future_date": cur.get("last_future_date"),
            })
        elif cid not in old_venues:
            # First sighting on a failed/deployed=false run: keep the row so the
            # heartbeat shows it, but there is no trusted baseline yet.
            base.setdefault("dates", {})
            base.setdefault("last_ok_at", None)
            base.setdefault("last_ok_count", 0)
            base.setdefault("last_future_date", None)
        venues[cid] = base
    doc["venues"] = venues

    attention = consecutive >= 3
    for cur in venues.values():
        if int(cur.get("stale_streak") or 0) >= 3:
            attention = True
        last_ok_at = _parse_dt(cur.get("last_ok_at"))
        if last_ok_at and (now - last_ok_at) > timedelta(days=7):
            attention = True
    doc["attention"] = attention
    doc.pop("generated_at", None)

    text = json.dumps(doc, indent=2, sort_keys=True) + "\n"
    changed = text != old_text
    if changed:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
    print(f"changed={'true' if changed else 'false'}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("failures")
    p.add_argument("--since", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--db")
    p.add_argument("--registry")
    p.set_defaults(func=cmd_failures)

    p = sub.add_parser("gate")
    p.add_argument("--out", required=True)
    p.add_argument("--since", required=True)
    p.add_argument("--previous")
    p.add_argument("--db")
    p.add_argument("--registry")
    p.add_argument("--retried")
    p.add_argument("--force-failure", action="store_true")
    p.add_argument("--dry", action="store_true")
    p.set_defaults(func=cmd_gate)

    p = sub.add_parser("record")
    p.add_argument("--from", dest="from_path", required=True)
    p.add_argument("--ok", required=True, choices=["true", "false"])
    p.add_argument("--deployed", required=True, choices=["true", "false"])
    p.add_argument("--out", required=True)
    p.add_argument("--now")
    p.set_defaults(func=cmd_record)

    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
