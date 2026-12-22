"""Central de backups: criação consistente com WAL, verificação, restauração, rollback e retenção.

Somente bancos sintéticos em ``tmp_path``. Nenhum banco real é lido ou alterado.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import threading
import time
import zipfile
from collections import namedtuple
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from findesk.backup import archive
from findesk.backup import restore as backup_restore
from findesk.backup.journal import JOURNAL_FILE, ROLLBACK_DIR, STAGING_PREFIX, write_journal
from findesk.backup.scheduler import auto_due
from findesk.backup.service import BackupService, get_service
from findesk.backup.settings import BackupSettings, BackupState, SettingsStore
from findesk.core.errors import ConflictError, FileAccessError, ValidationError
from findesk.services.workspace import WorkspaceManager, log_operation_start
from findesk.storage.db import MIGRATIONS, SCHEMA_VERSION, Database


# ------------------------------------------------------------------ utilitários
def put(db: Database, prefix: str, n: int) -> None:
    with db.transaction() as conn:
        conn.executemany("INSERT OR REPLACE INTO settings(key, value) VALUES (?, ?)", [(f"{prefix}{i}", f"v{i}") for i in range(n)])


def keys(db: Database, prefix: str = "") -> set[str]:
    return {r["key"] for r in db.query("SELECT key FROM settings WHERE key LIKE ?", (prefix + "%",))}


def zip_db_keys(zip_path: Path, workspace: str, tmp: Path) -> set[str]:
    out = tmp / f"x-{workspace}-{time.time_ns()}.sqlite3"
    with zipfile.ZipFile(zip_path) as zf:
        out.write_bytes(zf.read(archive.db_entry(workspace)))
    conn = sqlite3.connect(out)
    try:
        return {r[0] for r in conn.execute("SELECT key FROM settings")}
    finally:
        conn.close()


def rebuild(zip_path: Path, transform: Callable[[dict[str, bytes]], None], *, fix_manifest: bool) -> None:
    """Reescreve o zip aplicando ``transform`` às entradas; opcionalmente recalcula o manifesto."""
    with zipfile.ZipFile(zip_path) as zf:
        entries = {i.filename: zf.read(i.filename) for i in zf.infolist()}
    transform(entries)
    if fix_manifest:
        man = json.loads(entries[archive.MANIFEST])
        for it in man["items"]:
            data = entries[it["name"]]
            it["sha256"] = hashlib.sha256(data).hexdigest()
            it["size"] = len(data)
        man["items_digest"] = archive.items_digest(man["items"])
        entries[archive.MANIFEST] = json.dumps(man).encode()
    zip_path.unlink()
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)


def sha(path: Path) -> str | None:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None


@pytest.fixture
def svc(ws: WorkspaceManager) -> BackupService:
    put(ws.db("personal"), "p", 50)
    return get_service(ws)


def default_zips(svc: BackupService, kind: str | None = None) -> list[Path]:
    return sorted(p for p in svc.default_dir().iterdir() if archive.is_backup_name(p.name) and (kind is None or f"-{kind}" in p.name))


# ------------------------------------------------------------------ criação
def test_backup_while_writing_in_wal_contains_recent_data(svc: BackupService, ws: WorkspaceManager, tmp_path: Path) -> None:
    db = ws.db("personal")
    put(db, "recent", 300)
    wal = ws.data_dir / "personal.sqlite3-wal"
    assert wal.exists() and wal.stat().st_size > 0  # dados recentes ainda estão no WAL (sem checkpoint)

    stop = threading.Event()

    def writer() -> None:
        i = 0
        while not stop.is_set():
            with db.transaction() as conn:
                conn.execute("INSERT OR REPLACE INTO settings(key, value) VALUES (?, ?)", (f"live{i}", "x"))
            i += 1

    t = threading.Thread(target=writer)
    t.start()
    try:
        result = svc.create()
    finally:
        stop.set()
        t.join()
    zp = svc.default_dir() / result["name"]
    got = zip_db_keys(zp, "personal", tmp_path)
    assert {f"recent{i}" for i in range(300)} <= got and {f"p{i}" for i in range(50)} <= got
    v = svc.verify("default", result["name"])
    assert v["ok"], v["problems"]
    with zipfile.ZipFile(zp) as zf:
        man = json.loads(zf.read(archive.MANIFEST))
        names = set(zf.namelist())
    assert man["format"] == "findesk-backup" and man["schema_version"] == SCHEMA_VERSION and man["kind"] == "manual"
    assert man["workspaces"]["personal"]["schema_version"] == SCHEMA_VERSION
    assert {"manifest.json", "databases/personal.sqlite3"} <= names
    assert not any(n.endswith(("-wal", "-shm")) for n in names)
    # sem caminhos pessoais no manifesto
    text = json.dumps(man)
    assert str(tmp_path) not in text and str(tmp_path).replace("\\", "/") not in text and "Users" not in text


def test_backup_includes_ai_settings_and_receipts_and_excludes_logs(svc: BackupService, ws: WorkspaceManager) -> None:
    (ws.data_dir / "ai_settings.json").write_text('{"enabled": false}', encoding="utf-8")
    rec = ws.data_dir / "receipts" / "2026" / "12"
    rec.mkdir(parents=True)
    (rec / "nota.pdf").write_bytes(b"%PDF-1.4 sintetico")
    (ws.data_dir / "engine.log").write_text("log", encoding="utf-8")
    (ws.data_dir / "backup_settings.json").write_text("{}", encoding="utf-8")
    r = svc.create()
    with zipfile.ZipFile(svc.default_dir() / r["name"]) as zf:
        names = set(zf.namelist())
    assert "settings/ai_settings.json" in names and "files/receipts/2026/12/nota.pdf" in names
    assert not any("log" in n or "backup_settings" in n for n in names)
    listed = svc.list_backups()["items"][0]
    assert listed["has_settings"] and listed["receipts"] == 1 and listed["workspaces"] == ["personal"]
    assert listed["verified"] and listed["verified"]["ok"]  # validado ao gravar


def test_backup_with_both_workspaces_and_status(svc: BackupService, ws: WorkspaceManager) -> None:
    put(ws.db("demo"), "d", 10)
    r = svc.create()
    assert r["workspaces"] == ["personal", "demo"]
    st = svc.status()
    assert st["last"]["ok"] and st["last"]["name"] == r["name"]
    assert st["destination"]["available"] and st["destination"]["count"] == 1
    assert st["destination"]["used_bytes"] == r["size"] and st["destination"]["free_bytes"] > 0
    assert st["settings"]["auto_enabled"] is False  # desligado por padrão
    assert st["depends_on_app_open"] is True


def test_custom_destination_disconnected_gives_clear_error(svc: BackupService, tmp_path: Path) -> None:
    ext = tmp_path / "hd-externo" / "Backups"
    ext.mkdir(parents=True)
    svc.update_settings({}, out_dir_path=str(ext))
    ok = svc.create()
    assert (ext / ok["name"]).exists()
    shutil.rmtree(tmp_path / "hd-externo")  # disco desconectado
    with pytest.raises(FileAccessError) as e:
        svc.create()
    assert e.value.code == "backup_dir_unavailable" and "disco externo" in e.value.message
    assert str(tmp_path) not in e.value.message
    assert not ext.exists()  # nenhuma pasta criada em outro lugar / recriada
    st = svc.status()
    assert st["destination"]["available"] is False and st["last"]["ok"] is False and st["last"]["error_code"] == "backup_dir_unavailable"
    listing = svc.list_backups()
    assert listing["custom_error"]["code"] == "backup_dir_unavailable"
    # voltar ao padrão funciona
    svc.update_settings({"destination": "default"})
    assert svc.create()["location"] == "default"


def test_disk_full_is_reported_and_leaves_nothing(svc: BackupService, monkeypatch: pytest.MonkeyPatch) -> None:
    Usage = namedtuple("Usage", "total used free")
    monkeypatch.setattr(shutil, "disk_usage", lambda _p: Usage(10**9, 10**9 - 1024, 1024))
    with pytest.raises(FileAccessError) as e:
        svc.create()
    assert e.value.code == "disk_full"
    assert default_zips(svc) == []
    assert not any(p.name.startswith(STAGING_PREFIX) for p in (svc.data_dir / "backups").iterdir())


def test_disk_full_during_write_is_translated(svc: BackupService, monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*_a: Any, **_k: Any) -> Any:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(archive, "write_zip", boom)
    with pytest.raises(FileAccessError) as e:
        svc.create()
    assert e.value.code == "disk_full"
    assert default_zips(svc) == [] and not [p for p in svc.default_dir().iterdir() if p.name.endswith(".tmp")]


# ------------------------------------------------------------------ verificação
def test_verify_detects_tampering(svc: BackupService, ws: WorkspaceManager) -> None:
    def fresh() -> Path:
        return svc.default_dir() / svc.create()["name"]

    # 1) conteúdo do banco trocado, manifesto antigo: sha divergente
    z1 = fresh()

    def swap_db(e: dict[str, bytes]) -> None:
        data = bytearray(e["databases/personal.sqlite3"])
        data[-100] ^= 0xFF
        e["databases/personal.sqlite3"] = bytes(data)

    rebuild(z1, swap_db, fix_manifest=False)
    r1 = svc.verify("default", z1.name)
    assert not r1["ok"] and {p["code"] for p in r1["problems"]} & {"sha_mismatch"}

    # 2) bytes do zip corrompidos
    z2 = fresh()
    raw = bytearray(z2.read_bytes())
    for i in range(200, min(len(raw) - 200, 4000)):
        raw[i] ^= 0x5A
    z2.write_bytes(bytes(raw))
    r2 = svc.verify("default", z2.name)
    assert not r2["ok"]

    # 3) banco corrompido com manifesto recalculado (hash confere, integrity_check não)
    z3 = fresh()

    def corrupt(e: dict[str, bytes]) -> None:
        data = bytearray(e["databases/personal.sqlite3"])
        page = 4096
        for i in range(page, min(len(data), page * 3)):
            data[i] = 0xAB
        e["databases/personal.sqlite3"] = bytes(data)

    rebuild(z3, corrupt, fix_manifest=True)
    r3 = svc.verify("default", z3.name)
    assert not r3["ok"] and any(p["code"] == "db_corrupted" for p in r3["problems"])

    # 4) manifesto editado sem recalcular o digest
    z4 = fresh()

    def edit_manifest(e: dict[str, bytes]) -> None:
        man = json.loads(e[archive.MANIFEST])
        man["items"][0]["size"] += 1
        e[archive.MANIFEST] = json.dumps(man).encode()

    rebuild(z4, edit_manifest, fix_manifest=False)
    r4 = svc.verify("default", z4.name)
    assert not r4["ok"] and any(p["code"] == "manifest_mismatch" for p in r4["problems"])

    # 5) item fora do manifesto
    z5 = fresh()
    rebuild(z5, lambda e: e.__setitem__("files/receipts/extra.pdf", b"x"), fix_manifest=False)
    assert any(p["code"] == "unexpected_entries" for p in svc.verify("default", z5.name)["problems"])

    # a listagem mostra o resultado da verificação
    items = {it["name"]: it for it in svc.list_backups()["items"]}
    assert items[z1.name]["verified"] == {"ok": False, "at": items[z1.name]["verified"]["at"]}

    # restaurar um backup adulterado é recusado e nada muda
    before = keys(ws.db("personal"))
    with pytest.raises(ValidationError) as e:
        backup_restore.restore(svc, "default", z3.name, ["personal"])
    assert e.value.code == "backup_invalid" and keys(ws.db("personal")) == before


def test_member_names_reject_traversal() -> None:
    assert archive.safe_member("databases/personal.sqlite3")
    assert archive.safe_member("files/receipts/2026/nota.pdf")
    for bad in ("../x", "files/receipts/../../x", "/abs", "C:/x", "files\\receipts\\x", "databases/outro.sqlite3", "files/receipts", "x/y"):
        assert not archive.safe_member(bad), bad


def test_restore_refuses_traversal_in_manifest(svc: BackupService, ws: WorkspaceManager) -> None:
    z = svc.default_dir() / svc.create()["name"]

    def evil(e: dict[str, bytes]) -> None:
        e["files/receipts/../../evil.txt"] = b"x"
        man = json.loads(e[archive.MANIFEST])
        man["items"].append({"name": "files/receipts/../../evil.txt", "sha256": hashlib.sha256(b"x").hexdigest(), "size": 1})
        man["items_digest"] = archive.items_digest(man["items"])
        e[archive.MANIFEST] = json.dumps(man).encode()

    rebuild(z, evil, fix_manifest=False)
    with pytest.raises(ValidationError) as e:
        backup_restore.restore(svc, "default", z.name, ["personal"], restore_files=True)
    assert e.value.code == "backup_invalid"
    assert not (ws.data_dir.parent / "evil.txt").exists() and not (ws.data_dir / "evil.txt").exists()


# ------------------------------------------------------------------ restauração
def test_full_restore_with_safety_backup(svc: BackupService, ws: WorkspaceManager, tmp_path: Path) -> None:
    db = ws.db("personal")
    backup = svc.create()
    with db.transaction() as conn:
        conn.execute("DELETE FROM settings WHERE key LIKE 'p1%'")
    put(db, "after", 7)
    changed = keys(db)

    r = backup_restore.restore(svc, "default", backup["name"], ["personal"])
    assert r["restored"] == ["personal"] and r["safety_backup"]
    restored = ws.db("personal")
    assert restored is not db  # conexão reaberta
    assert keys(restored, "p") == {f"p{i}" for i in range(50)} and not keys(restored, "after")
    # backup de segurança contém o estado anterior à restauração
    safety = svc.default_dir() / r["safety_backup"]
    assert "-safety" in safety.name and zip_db_keys(safety, "personal", tmp_path) == changed
    # histórico registrado no ambiente restaurado; sem diário nem pastas temporárias
    ops = restored.query("SELECT kind, status FROM operations WHERE kind='restore'")
    assert [(o["kind"], o["status"]) for o in ops] == [("restore", "completed")]
    assert not (ws.data_dir / "backups" / JOURNAL_FILE).exists()
    assert not any(p.name.startswith(STAGING_PREFIX) for p in (ws.data_dir / "backups").iterdir())
    kinds = [it["kind"] for it in svc.list_backups()["items"]]
    assert "safety" in kinds and "manual" in kinds
    assert svc.status()["last_restore_at"]


def test_rollback_when_check_fails_after_replace(svc: BackupService, ws: WorkspaceManager, monkeypatch: pytest.MonkeyPatch) -> None:
    backup = svc.create()
    put(ws.db("personal"), "after", 5)
    expected = keys(ws.db("personal"))

    def fail(_db: Database) -> None:
        raise ValidationError("simulado", code="restore_check_failed")

    monkeypatch.setattr(backup_restore, "check_restored", fail)
    with pytest.raises(FileAccessError) as e:
        backup_restore.restore(svc, "default", backup["name"], ["personal"])
    assert e.value.code == "restore_failed" and "estado anterior foi mantido" in e.value.message
    assert keys(ws.db("personal")) == expected  # originais de volta e app funcionando
    put(ws.db("personal"), "ainda_grava", 1)
    assert not (ws.data_dir / "backups" / JOURNAL_FILE).exists()
    assert not any(p.name.startswith(STAGING_PREFIX) for p in (ws.data_dir / "backups").iterdir())


def test_rollback_when_replace_fails_midway(svc: BackupService, ws: WorkspaceManager, monkeypatch: pytest.MonkeyPatch) -> None:
    put(ws.db("demo"), "d", 3)
    backup = svc.create()
    put(ws.db("personal"), "after", 5)
    put(ws.db("demo"), "dafter", 2)
    exp_p, exp_d = keys(ws.db("personal")), keys(ws.db("demo"))
    real_replace = os.replace

    def flaky(src: Any, dst: Any) -> None:
        # falha ao colocar o SEGUNDO banco (o primeiro já foi trocado)
        if str(dst).endswith("demo.sqlite3") and "extract" in str(src):
            raise PermissionError(32, "arquivo em uso")
        real_replace(src, dst)

    monkeypatch.setattr(backup_restore.os, "replace", flaky)
    with pytest.raises(FileAccessError) as e:
        backup_restore.restore(svc, "default", backup["name"], ["personal", "demo"])
    monkeypatch.setattr(backup_restore.os, "replace", real_replace)
    assert e.value.code == "restore_failed"
    assert keys(ws.db("personal")) == exp_p and keys(ws.db("demo")) == exp_d


def test_restore_demo_never_touches_personal(svc: BackupService, ws: WorkspaceManager) -> None:
    put(ws.db("demo"), "d", 4)
    backup = svc.create()
    put(ws.db("personal"), "after", 3)
    put(ws.db("demo"), "dafter", 3)
    personal_db = ws.db("personal")
    ws.db("personal").conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    files = [ws.data_dir / f"personal.sqlite3{s}" for s in ("", "-wal", "-shm")]
    before = [(sha(f), f.stat().st_mtime_ns if f.exists() else None) for f in files[:2]]

    r = backup_restore.restore(svc, "default", backup["name"], ["demo"])
    assert r["restored"] == ["demo"]
    assert keys(ws.db("demo"), "d") == {"d0", "d1", "d2", "d3"}
    assert ws.db("personal") is personal_db  # conexão pessoal nem foi fechada
    assert keys(ws.db("personal"), "after") == {"after0", "after1", "after2"}
    assert [(sha(f), f.stat().st_mtime_ns if f.exists() else None) for f in files[:2]] == before
    # o backup de segurança só contém a demonstração
    safety = svc.default_dir() / r["safety_backup"]
    with zipfile.ZipFile(safety) as zf:
        assert "databases/personal.sqlite3" not in zf.namelist()


def test_restore_refuses_newer_schema(svc: BackupService, ws: WorkspaceManager) -> None:
    z = svc.default_dir() / svc.create()["name"]
    newer = SCHEMA_VERSION + 1

    def bump(e: dict[str, bytes]) -> None:
        tmp = ws.data_dir / "tmp-bump.sqlite3"
        tmp.write_bytes(e["databases/personal.sqlite3"])
        c = sqlite3.connect(tmp)
        c.execute(f"PRAGMA user_version = {newer}")
        c.close()
        e["databases/personal.sqlite3"] = tmp.read_bytes()
        tmp.unlink()
        man = json.loads(e[archive.MANIFEST])
        man["workspaces"]["personal"]["schema_version"] = newer
        e[archive.MANIFEST] = json.dumps(man).encode()

    rebuild(z, bump, fix_manifest=True)
    item = next(it for it in svc.list_backups()["items"] if it["name"] == z.name)
    assert item["newer_schema"] is True
    v = svc.verify("default", z.name)
    assert v["ok"] and v["newer_schema"]
    before = keys(ws.db("personal"))
    with pytest.raises(ValidationError) as e:
        backup_restore.restore(svc, "default", z.name, ["personal"])
    assert e.value.code == "backup_newer_schema" and keys(ws.db("personal")) == before


def test_restore_older_schema_is_migrated(svc: BackupService, ws: WorkspaceManager) -> None:
    z = svc.default_dir() / svc.create()["name"]

    def downgrade(e: dict[str, bytes]) -> None:
        tmp = ws.data_dir / "tmp-old.sqlite3"
        c = sqlite3.connect(tmp)
        c.executescript(MIGRATIONS[0][1] + "\nPRAGMA user_version = 1;")
        c.execute("INSERT INTO settings(key, value) VALUES ('antigo', '1')")
        c.commit()
        c.close()
        e["databases/personal.sqlite3"] = tmp.read_bytes()
        tmp.unlink()
        man = json.loads(e[archive.MANIFEST])
        man["workspaces"]["personal"]["schema_version"] = 1
        e[archive.MANIFEST] = json.dumps(man).encode()

    rebuild(z, downgrade, fix_manifest=True)
    r = backup_restore.restore(svc, "default", z.name, ["personal"])
    assert r["migrated_from"] == {"personal": 1}
    db = ws.db("personal")
    assert db.schema_version() == SCHEMA_VERSION and keys(db) >= {"antigo"}


def test_restore_refused_while_operation_running(svc: BackupService, ws: WorkspaceManager) -> None:
    backup = svc.create()
    log_operation_start(ws.db("personal"), "import", "Importação longa")
    with pytest.raises(ConflictError) as e:
        backup_restore.restore(svc, "default", backup["name"], ["personal"])
    assert e.value.code == "operation_in_progress"
    assert not (ws.data_dir / "backups" / JOURNAL_FILE).exists()


def test_maintenance_gate_blocks_other_threads(ws: WorkspaceManager) -> None:
    ws.db("personal")
    errors: list[str] = []
    with ws.exclusive(["personal"]):
        ws.db("personal")  # a própria thread continua usando

        def other() -> None:
            try:
                ws.db("personal")
            except ConflictError as exc:
                errors.append(exc.code)

        t = threading.Thread(target=other)
        t.start()
        t.join()
        ws.db("demo")  # outro ambiente segue livre
    assert errors == ["restore_in_progress"]
    ws.db("personal")


def test_restore_settings_and_receipts_are_optional_and_non_destructive(svc: BackupService, ws: WorkspaceManager) -> None:
    (ws.data_dir / "ai_settings.json").write_text('{"enabled": true}', encoding="utf-8")
    rec = ws.data_dir / "receipts"
    rec.mkdir()
    (rec / "a.pdf").write_bytes(b"A-original")
    (rec / "b.pdf").write_bytes(b"B")
    backup = svc.create()
    (ws.data_dir / "ai_settings.json").write_text('{"enabled": false}', encoding="utf-8")
    (rec / "a.pdf").write_bytes(b"A-editado")
    (rec / "b.pdf").unlink()

    r = backup_restore.restore(svc, "default", backup["name"], ["personal"])
    assert r["receipts"] is None and not r["settings_restored"]
    assert (ws.data_dir / "ai_settings.json").read_text(encoding="utf-8") == '{"enabled": false}'
    assert not (rec / "b.pdf").exists()

    r = backup_restore.restore(svc, "default", backup["name"], ["personal"], restore_files=True, restore_settings=True)
    assert r["settings_restored"] and r["receipts"] == {"added": 1, "kept": 1}
    assert (ws.data_dir / "ai_settings.json").read_text(encoding="utf-8") == '{"enabled": true}'
    assert (rec / "b.pdf").read_bytes() == b"B" and (rec / "a.pdf").read_bytes() == b"A-editado"  # nunca sobrescreve


def test_interrupted_restore_is_rolled_back_on_next_start(tmp_path: Path) -> None:
    data = tmp_path / "data"
    m = WorkspaceManager(data)
    put(m.db("personal"), "orig", 3)
    m.close()
    # simula a queda: original já movido para rollback/, arquivo "novo" no lugar, diário sem commit
    staging = data / "backups" / f"{STAGING_PREFIX}crash"
    (staging / ROLLBACK_DIR).mkdir(parents=True)
    os.replace(data / "personal.sqlite3", staging / ROLLBACK_DIR / "personal.sqlite3")
    other = Database(data / "personal.sqlite3")
    put(other, "novo", 2)
    other.close()
    write_journal(data, {"version": 1, "staging": staging.name, "workspaces": {"personal": {"had_original": True}}})

    m2 = WorkspaceManager(data)
    try:
        assert m2.recovered_restore == ["personal"]
        assert keys(m2.db("personal")) == {"orig0", "orig1", "orig2"}
        assert not (data / "backups" / JOURNAL_FILE).exists() and not staging.exists()
    finally:
        m2.close()


def test_committed_journal_is_only_cleaned_up(tmp_path: Path) -> None:
    data = tmp_path / "data"
    m = WorkspaceManager(data)
    put(m.db("personal"), "novo", 2)
    m.close()
    staging = data / "backups" / f"{STAGING_PREFIX}ok"
    (staging / ROLLBACK_DIR).mkdir(parents=True)
    write_journal(data, {"version": 1, "staging": staging.name, "committed": True, "workspaces": {"personal": {"had_original": True}}})
    m2 = WorkspaceManager(data)
    try:
        assert m2.recovered_restore == [] and keys(m2.db("personal")) == {"novo0", "novo1"}
    finally:
        m2.close()


# ------------------------------------------------------------------ retenção
def test_retention_deletes_only_findesk_backups(svc: BackupService) -> None:
    d = svc.default_dir()
    d.mkdir(parents=True, exist_ok=True)
    (d / "anotacoes.txt").write_text("não é backup", encoding="utf-8")
    (d / "findesk-backup-20200101T000000Z-manual.zip").write_bytes(b"danificado")  # nome igual, sem manifesto
    with zipfile.ZipFile(d / "findesk-backup-20200102T000000Z-manual.zip", "w") as zf:  # zip de outro programa
        zf.writestr("manifest.json", json.dumps({"format": "outro"}))
    (d / "planilha.zip").write_bytes(b"PK")
    svc.update_settings({"retention": 2})
    names = [svc.create()["name"] for _ in range(4)]
    ours = [it["name"] for it in svc.list_backups()["items"] if it["valid"] and it["kind"] == "manual"]
    assert sorted(ours) == sorted(names[-2:])  # os 2 mais recentes
    for keep in ("anotacoes.txt", "findesk-backup-20200101T000000Z-manual.zip", "findesk-backup-20200102T000000Z-manual.zip", "planilha.zip"):
        assert (d / keep).exists(), keep


def test_retention_keeps_limited_safety_backups_separately(svc: BackupService, ws: WorkspaceManager) -> None:
    svc.update_settings({"retention": 1})
    b = svc.create()
    for _ in range(7):
        backup_restore.restore(svc, "default", b["name"], ["personal"])
    items = svc.list_backups()["items"]
    assert sum(1 for it in items if it["kind"] == "safety") == 5
    assert [it["name"] for it in items if it["kind"] == "manual"] == [b["name"]]


# ------------------------------------------------------------------ automático
def _settings(**kw: Any) -> BackupSettings:
    state = kw.pop("state", BackupState())
    return BackupSettings(state=state, **kw)


def test_auto_due_rules() -> None:
    now = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)
    iso = lambda d: d.isoformat()  # noqa: E731
    assert not auto_due(_settings(), "open", now)  # desligado por padrão
    assert auto_due(_settings(auto_enabled=True), "open", now)
    s = _settings(auto_enabled=True, interval_hours=24, state=BackupState(last_auto_at=iso(now - timedelta(minutes=30))))
    assert not auto_due(s, "open", now) and not auto_due(s, "timer", now)
    s = _settings(auto_enabled=True, interval_hours=24, state=BackupState(last_auto_at=iso(now - timedelta(hours=2))))
    assert auto_due(s, "open", now) and not auto_due(s, "timer", now)
    s = _settings(auto_enabled=True, interval_hours=24, state=BackupState(last_auto_at=iso(now - timedelta(hours=25))))
    assert auto_due(s, "timer", now)
    s = _settings(auto_enabled=True, interval_hours=0, on_open=True, state=BackupState(last_auto_at=iso(now - timedelta(days=9))))
    assert not auto_due(s, "timer", now) and auto_due(s, "open", now)
    s = _settings(auto_enabled=True, on_open=False, interval_hours=6, state=BackupState(last_auto_at=iso(now - timedelta(hours=2))))
    assert not auto_due(s, "open", now)


def test_auto_backup_respects_interval(svc: BackupService, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(svc.scheduler, "refresh", lambda: None)  # sem a thread real: chamadas determinísticas
    svc.update_settings({"auto_enabled": True, "interval_hours": 24, "on_open": False})
    now = datetime.now(UTC)
    first = svc.scheduler.run_if_due("timer", now)
    assert first is not None and first.get("kind") == "auto"
    assert svc.scheduler.run_if_due("timer", now + timedelta(hours=1)) is None
    assert svc.scheduler.run_if_due("timer", now + timedelta(hours=23)) is None
    again = svc.scheduler.run_if_due("timer", now + timedelta(hours=25))
    assert again is not None and again.get("kind") == "auto"
    assert len(default_zips(svc, "auto")) == 2
    svc.update_settings({"auto_enabled": False})
    assert svc.scheduler.run_if_due("timer", now + timedelta(days=30)) is None


def test_auto_backup_failure_is_recorded_without_crash(svc: BackupService, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(svc.scheduler, "refresh", lambda: None)
    ext = tmp_path / "usb"
    ext.mkdir()
    svc.update_settings({"auto_enabled": True, "interval_hours": 6}, out_dir_path=str(ext))
    ext.rmdir()
    r = svc.scheduler.run_if_due("timer", datetime.now(UTC))
    assert r == {"error": "backup_dir_unavailable"}
    st = svc.status()
    assert st["last"]["kind"] == "auto" and st["last"]["error_code"] == "backup_dir_unavailable" and st["last_auto_at"]
    assert not ext.exists()


def test_auto_backup_runs_when_app_opens(tmp_path: Path) -> None:
    data = tmp_path / "data"
    m0 = WorkspaceManager(data)
    put(m0.db("personal"), "p", 3)
    m0.close()
    store = SettingsStore(m0.data_dir)
    s = store.load()
    s.auto_enabled, s.on_open, s.interval_hours = True, True, 0
    store.save(s)

    m = WorkspaceManager(data)
    try:
        m.db("personal")  # "abrir o app": primeira abertura do banco neste processo
        snaps = data / "backups" / "snapshots"
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline and not (snaps.exists() and any(p.name.endswith("-auto.zip") for p in snaps.iterdir())):
            time.sleep(0.1)
        assert any(p.name.endswith("-auto.zip") for p in snaps.iterdir())
    finally:
        m.close()  # para o temporizador


def test_settings_validation(svc: BackupService, tmp_path: Path) -> None:
    with pytest.raises(ValidationError):
        svc.update_settings({"interval_hours": 5})
    with pytest.raises(ValidationError):
        svc.update_settings({"destination": "custom"})  # sem pasta escolhida
    with pytest.raises(FileAccessError):
        svc.update_settings({}, out_dir_path=str(tmp_path / "nao-existe"))
    assert svc.status()["settings"]["destination"] == "default"

