//! Allowlist de métodos que a interface pode chamar. Espelha o motor:
//! `engine/findesk/protocol/methods.py` (núcleo) e `protocol/m_<modulo>.py` (um arquivo por módulo).
//! Cada módulo edita somente o próprio arquivo `allow/<modulo>.rs`.

mod sheets;
mod documents;
mod finance;
mod transactions;
mod backup;
mod automations;
mod recon;

/// Métodos do núcleo (planilhas, conciliação, relatórios, demonstração, IA).
pub const CORE: &[&str] = &[
    "engine.info",
    "workspace.set",
    "dataset.inspect",
    "dataset.import",
    "dataset.list",
    "dataset.rows",
    "dataset.suggest",
    "recon.run",
    "recon.list",
    "recon.get",
    "recon.groups",
    "recon.group",
    "recon.decide",
    "export.run",
    "export.list",
    "dashboard.summary",
    "history.list",
    "demo.load",
    "demo.reset",
    // FinDesk AI: o motor fala apenas com o Ollama em 127.0.0.1; nada aqui executa comandos.
    "ai.status",
    "ai.settings.update",
    "ai.settings.reset",
    "ai.model.load",
    "ai.model.unload",
    "ai.benchmark",
    "ai.chat",
    "ai.plan",
    "ai.action.run",
    "ai.dataset.insights",
    "ai.conversation.list",
    "ai.conversation.get",
    "ai.conversation.rename",
    "ai.conversation.delete",
    "ai.history.clear",
    "ai.document.add",
    "ai.document.list",
    "ai.document.remove",
    "$cancel",
];

const MODULES: &[&[&str]] = &[sheets::METHODS, documents::METHODS, finance::METHODS, transactions::METHODS, backup::METHODS, automations::METHODS, recon::METHODS];

pub fn is_allowed(method: &str) -> bool {
    CORE.contains(&method) || MODULES.iter().any(|m| m.contains(&method))
}

#[cfg(test)]
pub fn all() -> Vec<&'static str> {
    let mut v: Vec<&'static str> = CORE.to_vec();
    for m in MODULES {
        v.extend_from_slice(m);
    }
    v
}
