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

mod allow;


const INPUT_EXT: &[&str] = &["csv", "tsv", "txt", "xlsx"];
pub(crate) const DOC_EXT: &[&str] = &["pdf", "txt", "csv", "tsv", "xlsx"];
/// Origem das ferramentas de planilhas e documentos (o motor revalida cada extensão por operação).
pub(crate) const SOURCE_EXT: &[&str] = &["csv", "tsv", "txt", "xlsx", "pdf", "png", "jpg", "jpeg", "tif", "tiff", "bmp"];
const PDF_EXT: &[&str] = &["pdf"];
const IMAGE_EXT: &[&str] = &["png", "jpg", "jpeg", "tif", "tiff", "bmp"];
const MAX_FILES_PER_CALL: usize = 200;
/// Campos de caminho que só o Rust preenche. A interface nunca pode enviá-los.
const RESERVED_PATH_KEYS: &[&str] = &["path", "paths", "out_path", "out_dir_path", "folder_path"];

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
/// - `file` (token) vira `path`, e só para o tipo de uso correto (saída em `export.run`, documento em
///   `ai.document.add`, entrada ou origem nos demais);
/// - `files` (lista de tokens de entrada/origem) vira `paths`;
/// - `out_file` (token de saída) vira `out_path`; `out_dir` (pasta de saída) vira `out_dir_path`;
///   `folder` (pasta autorizada para leitura) vira `folder_path`;
/// - campos de caminho vindos da interface são sempre recusados;
/// - `ws` só é repassado quando é `personal` ou `demo`.
fn prepare_envelope(
    id: &str,
    method: &str,
    params: Value,
    ws: Option<String>,
    resolve: impl Fn(&str, TokenKind) -> Option<PathBuf>,
) -> Result<Value, Rejection> {
    if !allow::is_allowed(method) {
        return Err(("unknown_method", "Operação não permitida."));
    }
    let mut params = match params {
        Value::Object(m) => m,
        Value::Null => serde_json::Map::new(),
        _ => return Err(("invalid_params", "Parâmetros devem ser um objeto.")),
    };
    if RESERVED_PATH_KEYS.iter().any(|k| params.contains_key(*k)) {
        // A interface nunca envia caminhos diretamente, nem junto com um token.
        return Err(("invalid_params", "Caminhos de arquivo não são aceitos da interface."));
    }
    const BAD: Rejection = ("invalid_token", "Arquivo não autorizado. Selecione-o novamente.");
    let readable = |t: &str| resolve(t, TokenKind::Input).or_else(|| resolve(t, TokenKind::Source));
    let as_str = |p: PathBuf| Value::String(p.to_string_lossy().into_owned());
    if let Some(tok) = params.remove("file") {
        let tok = tok.as_str().ok_or(BAD)?;
        let path = match method {
            "export.run" => resolve(tok, TokenKind::Output),
            "ai.document.add" => resolve(tok, TokenKind::Document),
            _ => readable(tok),
        }
        .ok_or(BAD)?;
        params.insert("path".into(), as_str(path));
    }
    if let Some(list) = params.remove("files") {
        let list = list.as_array().ok_or(BAD)?;
        if list.is_empty() || list.len() > MAX_FILES_PER_CALL {
            return Err(("invalid_params", "Selecione de 1 a 200 arquivos."));
        }
        let mut paths = Vec::with_capacity(list.len());
        for t in list {
            paths.push(as_str(t.as_str().and_then(readable).ok_or(BAD)?));
        }
        params.insert("paths".into(), Value::Array(paths));
    }
    for (key, out_key, kind) in [
        ("out_file", "out_path", TokenKind::Output),
        ("out_dir", "out_dir_path", TokenKind::OutputDir),
        ("folder", "folder_path", TokenKind::Folder),
    ] {
        if let Some(tok) = params.remove(key) {
            let path = tok.as_str().and_then(|t| resolve(t, kind)).ok_or(BAD)?;
            params.insert(out_key.into(), as_str(path));
        }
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

#[derive(Serialize)]
struct PickedDir {
    token: String,
    name: String,
}

/// Arquivos de origem das ferramentas. `filter`: "sheets" | "pdf" | "images" | "pdf_images" | "any".
#[tauri::command]
async fn pick_source_files(
    app: tauri::AppHandle,
    tokens: State<'_, FileTokens>,
    filter: String,
    multiple: bool,
) -> Result<Vec<PickedFile>, String> {
    let (label, exts): (&str, Vec<&str>) = match filter.as_str() {
        "sheets" => ("Planilhas (CSV, TSV, TXT, XLSX)", INPUT_EXT.to_vec()),
        "pdf" => ("Documentos PDF", PDF_EXT.to_vec()),
        "images" => ("Imagens (PNG, JPG, TIFF, BMP)", IMAGE_EXT.to_vec()),
        "pdf_images" => ("PDF e imagens", [PDF_EXT, IMAGE_EXT].concat()),
        "any" => ("Planilhas, PDF e imagens", SOURCE_EXT.to_vec()),
        _ => return Err("filtro inválido".into()),
    };
    let dialog = app.dialog().file().set_title("Selecionar arquivos").add_filter(label, &exts);
    let list = if multiple {
        dialog.blocking_pick_files().unwrap_or_default()
    } else {
        dialog.blocking_pick_file().into_iter().collect()
    };
    let mut out = Vec::new();
    for fp in list.into_iter().take(MAX_FILES_PER_CALL) {
        let Ok(path) = fp.into_path() else { continue };
        let ok_ext = path
            .extension()
            .and_then(|e| e.to_str())
            .is_some_and(|e| exts.iter().any(|a| a.eq_ignore_ascii_case(e)));
        match tokens.register_source(&path).filter(|_| ok_ext) {
            Some(p) => out.push(p),
            None => return Err("unsupported_extension".into()),
        }
    }
    Ok(out)
}

/// Pasta para gravar arquivos novos (`kind` = "output") ou pasta autorizada para leitura (`kind` = "folder").
#[tauri::command]
async fn pick_directory(app: tauri::AppHandle, tokens: State<'_, FileTokens>, kind: String) -> Result<Option<PickedDir>, String> {
    let (title, k) = match kind.as_str() {
        "output" => ("Escolher pasta de saída", TokenKind::OutputDir),
        "folder" => ("Autorizar pasta para leitura", TokenKind::Folder),
        _ => return Err("tipo inválido".into()),
    };
    let Some(fp) = app.dialog().file().set_title(title).blocking_pick_folder() else {
        return Ok(None);
    };
    let path = fp.into_path().map_err(|_| "caminho inválido".to_string())?;
    Ok(tokens.register_dir(&path, k).map(|(token, name)| PickedDir { token, name }))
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
        "zip" => ("Arquivo compactado (ZIP)", "zip"),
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
                // Arrastar aceita planilhas, PDF e imagens; cada tela decide o que usa.
                let picked: Vec<PickedFile> = paths.iter().filter_map(|p| tokens.register_source(p)).collect();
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
            pick_source_files,
            pick_directory,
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
            ("src-1", TokenKind::Source) => Some(PathBuf::from("C:\\docs\\a.pdf")),
            ("src-2", TokenKind::Source) => Some(PathBuf::from("C:\\docs\\b.xlsx")),
            ("dir-1", TokenKind::OutputDir) => Some(PathBuf::from("C:\\saida")),
            ("fold-1", TokenKind::Folder) => Some(PathBuf::from("C:\\comprovantes")),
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
        fn keys(src: &str, header: &str) -> Vec<String> {
            let Some(start) = src.find(header) else { return vec![] };
            let block = &src[start + header.len()..];
            let block = &block[..block.find("\n}").unwrap_or(0)];
            block
                .lines()
                .filter(|l| l.starts_with("    \""))
                .filter_map(|l| l.trim().strip_prefix('"').and_then(|r| r.split('"').next()))
                .map(str::to_string)
                .collect()
        }
        let h = "METHODS: dict[str, Method] = {";
        let mut py: Vec<String> = keys(include_str!("../../engine/findesk/protocol/methods.py"), h);
        for src in [
            include_str!("../../engine/findesk/protocol/m_sheets.py"),
            include_str!("../../engine/findesk/protocol/m_documents.py"),
            include_str!("../../engine/findesk/protocol/m_finance.py"),
            include_str!("../../engine/findesk/protocol/m_transactions.py"),
            include_str!("../../engine/findesk/protocol/m_backup.py"),
            include_str!("../../engine/findesk/protocol/m_automations.py"),
            include_str!("../../engine/findesk/protocol/m_recon.py"),
        ] {
            py.extend(keys(src, h));
        }
        py.push("$cancel".into());
        py.sort_unstable();
        let mut rs: Vec<String> = allow::all().into_iter().map(str::to_string).collect();
        rs.sort_unstable();
        let mut dedup = rs.clone();
        dedup.dedup();
        assert_eq!(dedup.len(), rs.len(), "método repetido na allowlist");
        assert_eq!(rs, py);
    }

    #[test]
    fn paths_from_the_interface_are_always_rejected() {
        let r = call("dataset.import", json!({"path": "C:\\Windows\\win.ini"}), None);
        assert_eq!(r.unwrap_err().0, "invalid_params");
        let r = call("dataset.import", json!({"file": "in-1", "path": "C:\\x"}), None);
        assert_eq!(r.unwrap_err().0, "invalid_params");
        for key in ["paths", "out_path", "out_dir_path", "folder_path"] {
            let r = call("dataset.import", json!({ key: "C:\\x" }), None);
            assert_eq!(r.unwrap_err().0, "invalid_params", "{key}");
        }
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
    fn multi_file_and_directory_tokens_are_rewritten_by_kind() {
        let env = call("engine.info", json!({"files": ["src-1", "in-1", "src-2"], "out_dir": "dir-1"}), None).unwrap();
        assert_eq!(env["params"]["paths"], json!(["C:\\docs\\a.pdf", "C:\\dados\\pagamentos.csv", "C:\\docs\\b.xlsx"]));
        assert_eq!(env["params"]["out_dir_path"], "C:\\saida");
        assert!(env["params"].get("files").is_none() && env["params"].get("out_dir").is_none());
        let env = call("engine.info", json!({"folder": "fold-1", "out_file": "out-1"}), None).unwrap();
        assert_eq!(env["params"]["folder_path"], "C:\\comprovantes");
        assert_eq!(env["params"]["out_path"], "C:\\saida\\relatorio.xlsx");
        // Tipo errado: pasta de saída não serve como pasta de leitura, saída não serve como entrada.
        assert_eq!(call("engine.info", json!({"folder": "dir-1"}), None).unwrap_err().0, "invalid_token");
        assert_eq!(call("engine.info", json!({"files": ["out-1"]}), None).unwrap_err().0, "invalid_token");
        assert_eq!(call("engine.info", json!({"files": ["doc-1"]}), None).unwrap_err().0, "invalid_token");
        assert_eq!(call("engine.info", json!({"files": []}), None).unwrap_err().0, "invalid_params");
        assert_eq!(call("engine.info", json!({"files": "src-1"}), None).unwrap_err().0, "invalid_token");
        let many: Vec<&str> = vec!["src-1"; 201];
        assert_eq!(call("engine.info", json!({"files": many}), None).unwrap_err().0, "invalid_params");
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
