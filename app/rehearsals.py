"""试车单预演与班表启用的持久化。

预演绑定生成时的发布代次和快照校验和。启用前若有泊位停用导致发布变化，
代次或校验和对不上，旧预演即失效，拒绝凭它启用新表——哪怕命中张数没变。
"""

from app.domain.rehearsal import phone_checks_for
from app.errors import BusinessError, Conflict, Missing
from app.jsoncodec import dump, integer, load, object_value, text
from app.releases import active, checked_snapshot


def current_snapshot(db):
    release = active(db)
    if release is None:
        raise Missing("Publish a catalog before rehearsing trial sheets")
    # 校验发布快照未与校验和背离，并取得当前泊位记录。
    checked_snapshot(db, release)
    return release


def save_rehearsal(db, release, report):
    return db.execute(
        "INSERT INTO rehearsals(generation,snapshot_checksum,total,hits,pending_width,non_hits,report) "
        "VALUES (?,?,?,?,?,?,?)",
        (release["generation"], release["checksum"], report["total"], report["hits"],
         report["pending_width"], report["non_hits"], dump(report)),
    ).lastrowid


def get_rehearsal(db, rehearsal_id):
    integer(rehearsal_id, "rehearsal_id", 1)
    row = db.execute("SELECT * FROM rehearsals WHERE rehearsal_id=?", (rehearsal_id,)).fetchone()
    if row is None:
        raise Missing("Rehearsal does not exist")
    return row


def require_fresh(db, row):
    """预演必须仍对应当前发布，否则视为已失效（例如确认泊位停用后）。"""
    release = current_snapshot(db)
    if row["generation"] != release["generation"] or row["snapshot_checksum"] != release["checksum"]:
        raise Conflict(
            "Rehearsal is stale: a bay outage or republishing changed the live schedule; rerun the rehearsal",
            details={"rehearsal_generation": row["generation"], "live_generation": release["generation"],
                     "rehearsal_checksum": row["snapshot_checksum"], "live_checksum": release["checksum"]})
    return release


def activate(db, actor, body):
    body = object_value(body, "activation payload")
    table = text(body.get("table"), "table", 8)
    if table not in ("old", "new"):
        raise BusinessError("table must be 'old' or 'new'")
    row = get_rehearsal(db, integer(body.get("rehearsal_id"), "rehearsal_id", 1))
    release = require_fresh(db, row)
    report = load(row["report"])
    phone_checks = phone_checks_for(table, report)
    existing = db.execute("SELECT * FROM schedule_decisions WHERE singleton=1").fetchone()
    if existing is not None:
        # 该班已启用过班表：原单重试由 journal.once 回读同一结果，不会进到这里；
        # 换键再启则拒绝，避免一个班换两次表。
        raise Conflict("A schedule table is already active for this shift",
                       details={"active_table": existing["table_name"],
                                "phone_checks": existing["phone_checks"]})
    db.execute(
        "INSERT INTO schedule_decisions(singleton,rehearsal_id,table_name,phone_checks,actor,"
        "idempotency_key,generation) VALUES (1,?,?,?,?,?,?)",
        (row["rehearsal_id"], table, phone_checks, actor,
         text(body.get("idempotency_key"), "idempotency_key", 96), release["generation"]))
    saved = db.execute("SELECT * FROM schedule_decisions WHERE singleton=1").fetchone()
    return decision_payload(saved, row, report)


def decision_payload(row, rehearsal, report):
    return {"active_table": row["table_name"], "phone_checks": row["phone_checks"],
            "rehearsal_id": row["rehearsal_id"], "generation": row["generation"],
            "hits": report["hits"], "pending_width": report["pending_width"],
            "total": report["total"], "rehearsal_generation": rehearsal["generation"]}


def active_decision(db):
    row = db.execute("SELECT * FROM schedule_decisions WHERE singleton=1").fetchone()
    if row is None:
        return {"active_table": None, "phone_checks": 0, "message": "No schedule table has been activated yet"}
    rehearsal = get_rehearsal(db, row["rehearsal_id"])
    report = load(rehearsal["report"])
    return decision_payload(row, rehearsal, report)
