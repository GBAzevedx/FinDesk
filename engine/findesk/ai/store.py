"""Histórico local de conversas do FinDesk AI (banco do ambiente ativo)."""

from __future__ import annotations

import json
from typing import Any

from findesk.core.errors import NotFoundError
from findesk.storage.db import Database, utcnow

MAX_TITLE = 80


def _conv(r: Any) -> dict[str, Any]:
    return {
        "id": r["id"],
        "title": r["title"],
        "context": json.loads(r["context_json"]),
        "created_at": r["created_at"],
        "updated_at": r["updated_at"],
        "messages": r["n"] if "n" in r.keys() else None,
    }


def _msg(r: Any) -> dict[str, Any]:
    return {
        "id": r["id"],
        "role": r["role"],
        "content": r["content"],
        "status": r["status"],
        "model": r["model"],
        "stats": json.loads(r["stats_json"]),
        "created_at": r["created_at"],
    }


def create(db: Database, title: str, context: dict[str, Any]) -> int:
    now = utcnow()
    with db.transaction() as conn:
        cur = conn.execute(
            "INSERT INTO ai_conversations(title, context_json, created_at, updated_at) VALUES (?,?,?,?)",
            (title[:MAX_TITLE] or "Nova conversa", json.dumps(context, ensure_ascii=False), now, now),
        )
        return int(cur.lastrowid or 0)


def get(db: Database, conv_id: int) -> dict[str, Any]:
    r = db.query_one("SELECT * FROM ai_conversations WHERE id = ?", (conv_id,))
    if r is None:
        raise NotFoundError("Conversa não encontrada.", code="conversation_not_found")
    out = _conv(r)
    out["summary"] = r["summary"]
    out["summarized_upto"] = r["summarized_upto"]
    out["messages"] = [_msg(m) for m in db.query("SELECT * FROM ai_messages WHERE conversation_id = ? ORDER BY id", (conv_id,))]
    return out


def list_all(db: Database, search: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
    sql = "SELECT c.*, (SELECT COUNT(*) FROM ai_messages m WHERE m.conversation_id = c.id) AS n FROM ai_conversations c"
    params: tuple[Any, ...] = ()
    if search and search.strip():
        term = f"%{search.strip().lower().replace('%', '').replace('_', '')}%"
        sql += " WHERE LOWER(c.title) LIKE ? OR EXISTS (SELECT 1 FROM ai_messages m WHERE m.conversation_id = c.id AND LOWER(m.content) LIKE ?)"
        params = (term, term)
    sql += " ORDER BY c.updated_at DESC, c.id DESC LIMIT ?"
    return [_conv(r) for r in db.query(sql, (*params, limit))]


def rename(db: Database, conv_id: int, title: str) -> dict[str, Any]:
    get(db, conv_id)
    with db.transaction() as conn:
        conn.execute(
            "UPDATE ai_conversations SET title = ?, updated_at = ? WHERE id = ?",
            (title.strip()[:MAX_TITLE] or "Conversa", utcnow(), conv_id),
        )
    return {"id": conv_id, "title": title.strip()[:MAX_TITLE]}


def delete(db: Database, conv_id: int) -> dict[str, Any]:
    get(db, conv_id)
    with db.transaction() as conn:
        conn.execute("DELETE FROM ai_conversations WHERE id = ?", (conv_id,))
    return {"deleted": conv_id}


def clear(db: Database) -> dict[str, Any]:
    row = db.query_one("SELECT COUNT(*) AS n FROM ai_conversations")
    with db.transaction() as conn:
        conn.execute("DELETE FROM ai_conversations")
    # Libera as páginas apagadas para que o conteúdo não permaneça no arquivo.
    with db._lock:
        db.conn.execute("VACUUM")
    return {"deleted": int(row["n"]) if row else 0}


def add_message(
    db: Database,
    conv_id: int,
    role: str,
    content: str,
    *,
    status: str = "complete",
    model: str | None = None,
    stats: dict[str, Any] | None = None,
) -> int:
    now = utcnow()
    with db.transaction() as conn:
        cur = conn.execute(
            "INSERT INTO ai_messages(conversation_id, role, content, status, model, stats_json, created_at) VALUES (?,?,?,?,?,?,?)",
            (conv_id, role, content, status, model, json.dumps(stats or {}, ensure_ascii=False), now),
        )
        conn.execute("UPDATE ai_conversations SET updated_at = ? WHERE id = ?", (now, conv_id))
        return int(cur.lastrowid or 0)


def delete_last_assistant(db: Database, conv_id: int) -> str | None:
    """Para "Regenerar": remove a última resposta e devolve a pergunta que a originou."""
    last = db.query_one("SELECT id, role FROM ai_messages WHERE conversation_id = ? ORDER BY id DESC LIMIT 1", (conv_id,))
    if last is None:
        return None
    with db.transaction() as conn:
        if last["role"] == "assistant":
            conn.execute("DELETE FROM ai_messages WHERE id = ?", (last["id"],))
        user = conn.execute(
            "SELECT id, content FROM ai_messages WHERE conversation_id = ? AND role = 'user' ORDER BY id DESC LIMIT 1", (conv_id,)
        ).fetchone()
        if user is None:
            return None
        conn.execute("DELETE FROM ai_messages WHERE id = ?", (user["id"],))
        return str(user["content"])


def set_summary(db: Database, conv_id: int, summary: str, upto: int) -> None:
    with db.transaction() as conn:
        conn.execute("UPDATE ai_conversations SET summary = ?, summarized_upto = ? WHERE id = ?", (summary, upto, conv_id))


def set_context(db: Database, conv_id: int, context: dict[str, Any]) -> None:
    with db.transaction() as conn:
        conn.execute("UPDATE ai_conversations SET context_json = ? WHERE id = ?", (json.dumps(context, ensure_ascii=False), conv_id))
