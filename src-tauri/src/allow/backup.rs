//! Métodos do módulo `backup` (espelha `engine/findesk/protocol/m_backup.py`).
//! O destino escolhido chega como `out_dir` (token) e vira `out_dir_path` no `prepare_envelope`.

pub const METHODS: &[&str] = &[
    "backup.status",
    "backup.list",
    "backup.create",
    "backup.verify",
    "backup.restore",
    "backup.settings.update",
];
