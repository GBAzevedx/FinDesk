//! Shell desktop do FinDesk.
//!
//! Responsabilidades (e somente estas):
//! - iniciar/reiniciar/encerrar o motor Python local (processo filho, sem shell,
//!   caminho FIXO decidido aqui — o frontend nunca escolhe executáveis);
//! - repassar mensagens JSON-lines entre a interface e o motor, aceitando apenas
//!   métodos da lista permitida;
//! - abrir os diálogos nativos de arquivo e converter caminhos em tokens opacos
//!   (a interface nunca vê nem envia caminhos);
//! - registrar arquivos arrastados para a janela;
//! - manter um log local com rotação, sem dados financeiros.
//!
//! Não abre portas de rede, não faz telemetria e não executa comandos arbitrários.

use std::path::PathBuf;

mod engine;
mod files;
mod logging;

use engine::Engine;
use files::{FileTokens, TokenKind};
use serde::Serialize;
use serde_json::{json, Value};
use tauri::{Emitter, Manager, State, WindowEvent};
use tauri_plugin_dialog::DialogExt;

/// Métodos que a interface pode chamar. Espelha `engine/findesk/protocol/methods.py`.
const ALLOWED_METHODS: &[&str] = &[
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

const INPUT_EXT: &[&str] = &["csv", "tsv", "txt", "xlsx"];
pub(crate) const DOC_EXT: &[&str] = &["pdf", "txt", "csv", "tsv", "xlsx"];

#[derive(Serialize, Clone)]
struct PickedFile {
    token: String,
    name: String,
    size: u64,
}

#[derive(Serialize)]
struct PickedOutput {
    token: String,
    name: String,
}

fn reject(app: &tauri::AppHandle, id: &str, code: &str, message: &str) {
    let _ = app.emit(
        "engine://message",
        json!({"v": 1, "type": "result", "id": id, "ok": false, "error": {"code": code, "message": message}}),
    );
}

/// Recusa com código e mensagem amigável (pt-BR), devolvida à interface como resultado de erro.
type Rejection = (&'static str, &'static str);

fn valid_request_id(id: &str) -> bool {
    !id.is_empty() && id.len() <= 64 && id.chars().all(|c| c.is_ascii_alphanumeric() || "_.:-".contains(c))
}

/// Valida a chamada da interface e monta o envelope para o motor. Função pura, para teste.
///
/// - só métodos da allowlist;
/// - `params` precisa ser objeto (ou ausente);
/// - `file` (token) vira `path`, e só para o tipo de uso correto (saída em `export.run`, entrada nos demais);
/// - `path` vindo da interface é sempre recusado;
/// - `ws` só é repassado quando é `personal` ou `demo`.
fn prepare_envelope(
    id: &str,
    method: &str,
    params: Value,
    ws: Option<String>,
    resolve: impl Fn(&str, TokenKind) -> Option<PathBuf>,
) -> Result<Value, Rejection> {
    if !ALLOWED_METHODS.contains(&method) {
        return Err(("unknown_method", "Operação não permitida."));
    }
    let mut params = match params {
        Value::Object(m) => m,
        Value::Null => serde_json::Map::new(),
        _ => return Err(("invalid_params", "Parâmetros devem ser um objeto.")),
    };
    if params.contains_key("path") {
        // A interface nunca envia caminhos diretamente, nem junto com um token.
        return Err(("invalid_params", "Caminhos de arquivo não são aceitos da interface."));
    }
    if let Some(tok) = params.remove("file") {
        let expected = match method {
            "export.run" => TokenKind::Output,
            "ai.document.add" => TokenKind::Document,
            _ => TokenKind::Input,
        };
        let path = tok
            .as_str()
            .and_then(|t| resolve(t, expected))
            .ok_or(("invalid_token", "Arquivo não autorizado. Selecione-o novamente."))?;
        params.insert("path".into(), Value::String(path.to_string_lossy().into_owned()));
    }
    let mut envelope = json!({"v": 1, "id": id, "method": method, "params": Value::Object(params)});
    if let Some(w) = ws.filter(|w| w == "personal" || w == "demo") {
        envelope["ws"] = Value::String(w);
    }
    Ok(envelope)
}

#[tauri::command]
fn engine_call(
    app: tauri::AppHandle,
    engine: State<'_, Engine>,
    tokens: State<'_, FileTokens>,
    id: String,
    method: String,
    params: Value,
    ws: Option<String>,
) -> Result<(), String> {
    if !valid_request_id(&id) {
        return Err("identificador inválido".into());
    }
    let envelope = match prepare_envelope(&id, &method, params, ws, |t, k| tokens.resolve(t, k)) {
        Ok(e) => e,
        Err((code, message)) => {
            reject(&app, &id, code, message);
            return Ok(());
        }
    };
    if let Err(e) = engine.send(&envelope) {
        logging::write(&app, &format!("falha ao enviar ao motor: {}", e.kind()));
        reject(&app, &id, "engine_unavailable", "O motor de processamento não está disponível.");
    }
    Ok(())
}

#[tauri::command]
fn engine_status(app: tauri::AppHandle, engine: State<'_, Engine>) {
    engine.broadcast_status(&app);
}

#[tauri::command]
fn engine_restart(app: tauri::AppHandle, engine: State<'_, Engine>) {
    engine.restart(&app);
}

#[tauri::command]
async fn pick_input_files(app: tauri::AppHandle, tokens: State<'_, FileTokens>) -> Result<Vec<PickedFile>, String> {
    let picked = app
        .dialog()
        .file()
        .set_title("Selecionar planilhas")
        .add_filter("Planilhas (CSV, TSV, TXT, XLSX)", INPUT_EXT)
        .blocking_pick_files();
    let Some(list) = picked else { return Ok(vec![]) };
    let mut out = Vec::new();
    for fp in list {
        let Ok(path) = fp.into_path() else { continue };
        if let Some(p) = tokens.register_input(&path) {
            out.push(p);
        } else {
            return Err("unsupported_extension".into());
        }
    }
    Ok(out)
}

#[tauri::command]
async fn pick_documents(app: tauri::AppHandle, tokens: State<'_, FileTokens>) -> Result<Vec<PickedFile>, String> {
    let picked = app
        .dialog()
        .file()
        .set_title("Anexar documentos ao assistente")
        .add_filter("Documentos (PDF, TXT, CSV, XLSX)", DOC_EXT)
        .blocking_pick_files();
    let Some(list) = picked else { return Ok(vec![]) };
    let mut out = Vec::new();
    for fp in list {
        let Ok(path) = fp.into_path() else { continue };
        match tokens.register_document(&path) {
            Some(p) => out.push(p),
            None => return Err("unsupported_extension".into()),
        }
    }
    Ok(out)
}

#[tauri::command]
async fn pick_output_file(
    app: tauri::AppHandle,
    tokens: State<'_, FileTokens>,
    default_name: String,
    kind: String,
) -> Result<Option<PickedOutput>, String> {
    let (label, ext) = match kind.as_str() {
        "xlsx" => ("Pasta de trabalho do Excel", "xlsx"),
        "pdf" => ("Documento PDF", "pdf"),
        "csv" => ("CSV (separado por ponto e vírgula)", "csv"),
        _ => return Err("formato inválido".into()),
    };
    let safe_name: String = files::sanitize_file_name(&default_name, ext);
    let picked = app
        .dialog()
        .file()
        .set_title("Salvar relatório")
        .set_file_name(&safe_name)
        .add_filter(label, &[ext])
        .blocking_save_file();
    let Some(fp) = picked else { return Ok(None) };
    let path = fp.into_path().map_err(|_| "caminho inválido".to_string())?;
    Ok(tokens.register_output(&path, ext).map(|(token, name)| PickedOutput { token, name }))
}

pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .manage(Engine::default())
        .manage(FileTokens::default())
        .setup(|app| {
            logging::init(app.handle());
            app.state::<Engine>().start(app.handle());
            Ok(())
        })
        .on_window_event(|window, event| match event {
            WindowEvent::DragDrop(tauri::DragDropEvent::Drop { paths, .. }) => {
                let tokens = window.state::<FileTokens>();
                let picked: Vec<PickedFile> = paths.iter().filter_map(|p| tokens.register_input(p)).collect();
                let rejected = paths.len() - picked.len();
                let _ = window.emit("engine://dropped", json!({"files": picked, "rejected": rejected}));
            }
            WindowEvent::Destroyed => {
                window.state::<Engine>().shutdown();
            }
            _ => {}
        })
        .invoke_handler(tauri::generate_handler![
            engine_call,
            engine_status,
            engine_restart,
            pick_input_files,
            pick_documents,
            pick_output_file
        ])
        .run(tauri::generate_context!())
        .expect("falha ao iniciar o FinDesk");
}

#[cfg(test)]
mod tests {
    use super::*;

    fn resolver(token: &str, kind: TokenKind) -> Option<PathBuf> {
        match (token, kind) {
            ("in-1", TokenKind::Input) => Some(PathBuf::from("C:\\dados\\pagamentos.csv")),
            ("out-1", TokenKind::Output) => Some(PathBuf::from("C:\\saida\\relatorio.xlsx")),
            ("doc-1", TokenKind::Document) => Some(PathBuf::from("C:\\docs\\contrato.pdf")),
            _ => None,
        }
    }

    fn call(method: &str, params: Value, ws: Option<&str>) -> Result<Value, Rejection> {
        prepare_envelope("r1", method, params, ws.map(String::from), resolver)
    }

    #[test]
    fn allowlist_mirrors_engine_and_rejects_unknown_methods() {
        assert_eq!(call("os.system", json!({}), None).unwrap_err().0, "unknown_method");
        assert_eq!(call("$shutdown", json!({}), None).unwrap_err().0, "unknown_method");
        assert!(call("engine.info", Value::Null, None).is_ok());
    }

    #[test]
    fn allowlist_matches_python_methods_file() {
        // Mantém Rust e Python em sincronia: todo método do motor (exceto controle interno) está na allowlist.
        let src = include_str!("../../engine/findesk/protocol/methods.py");
        let block = &src[src.find("METHODS: dict[str, Method] = {").expect("METHODS")..];
        let block = &block[..block.find("\n}").expect("fim de METHODS")];
        let mut py: Vec<&str> = block
            .lines()
            .filter_map(|l| l.trim().strip_prefix('"').and_then(|r| r.split('"').next()))
            .collect();
        py.push("$cancel");
        py.sort_unstable();
        let mut rs = ALLOWED_METHODS.to_vec();
        rs.sort_unstable();
        assert_eq!(rs, py);
    }

    #[test]
    fn paths_from_the_interface_are_always_rejected() {
        let r = call("dataset.import", json!({"path": "C:\\Windows\\win.ini"}), None);
        assert_eq!(r.unwrap_err().0, "invalid_params");
        let r = call("dataset.import", json!({"file": "in-1", "path": "C:\\x"}), None);
        assert_eq!(r.unwrap_err().0, "invalid_params");
    }

    #[test]
    fn tokens_are_rewritten_only_for_the_right_use() {
        let env = call("dataset.import", json!({"file": "in-1", "name": "x"}), None).unwrap();
        assert_eq!(env["params"]["path"], "C:\\dados\\pagamentos.csv");
        assert!(env["params"].get("file").is_none());
        // Token de entrada não serve para gravar; token de saída não serve para ler.
        assert_eq!(call("export.run", json!({"file": "in-1"}), None).unwrap_err().0, "invalid_token");
        assert_eq!(
            call("dataset.inspect", json!({"file": "out-1"}), None).unwrap_err().0,
            "invalid_token"
        );
        assert_eq!(call("dataset.import", json!({"file": 42}), None).unwrap_err().0, "invalid_token");
        let env = call("export.run", json!({"file": "out-1", "run_id": 1}), None).unwrap();
        assert_eq!(env["params"]["path"], "C:\\saida\\relatorio.xlsx");
        // Documento do assistente: só com token de documento.
        let env = call("ai.document.add", json!({"file": "doc-1"}), None).unwrap();
        assert_eq!(env["params"]["path"], "C:\\docs\\contrato.pdf");
        assert_eq!(call("ai.document.add", json!({"file": "in-1"}), None).unwrap_err().0, "invalid_token");
        assert_eq!(call("dataset.import", json!({"file": "doc-1"}), None).unwrap_err().0, "invalid_token");
    }

    #[test]
    fn params_must_be_an_object_and_ws_is_filtered() {
        assert_eq!(call("dataset.list", json!([1, 2]), None).unwrap_err().0, "invalid_params");
        assert_eq!(call("dataset.list", json!({}), Some("demo")).unwrap()["ws"], "demo");
        assert!(call("dataset.list", json!({}), Some("../../x")).unwrap().get("ws").is_none());
    }

    #[test]
    fn request_ids_are_validated() {
        assert!(valid_request_id("r12_a.b:c-d"));
        assert!(!valid_request_id(""));
        assert!(!valid_request_id("a b"));
        assert!(!valid_request_id(&"x".repeat(65)));
    }
}
