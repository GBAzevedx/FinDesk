"""As migrações formam uma sequência sem buracos inesperados.

Uma migração vazia é pulada, mas o banco avança a versão para além dela. Por isso um número que ficou
vazio numa versão publicada nunca pode ganhar SQL depois: bancos já migrados jamais o aplicariam.
Os números reservados abaixo ficam vazios para sempre; esquema novo desses módulos usa o próximo número livre.
"""

from findesk.storage import db

RESERVED_FOREVER = {7, 8}  # m007_documents e m008_backup: os módulos não precisaram de tabelas.


def test_migration_versions_are_contiguous_except_reserved() -> None:
    versions = [v for v, _ in db.MIGRATIONS]
    assert versions == sorted(versions)
    assert len(versions) == len(set(versions))
    expected = [v for v in range(1, db.SCHEMA_VERSION + 1) if v not in RESERVED_FOREVER]
    assert versions == expected, "Número de migração reservado ganhou SQL ou faltou uma migração."


def test_fresh_database_reaches_latest_version(tmp_path) -> None:  # type: ignore[no-untyped-def]
    d = db.Database(tmp_path / "x.sqlite3")
    try:
        assert d.schema_version() == db.SCHEMA_VERSION
    finally:
        d.close()
