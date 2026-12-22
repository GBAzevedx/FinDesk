//! Log local com rotação por tamanho (5 MB × 3 arquivos).
//!
//! Recebe apenas eventos de ciclo de vida e rastros já sanitizados do motor.
//! Nunca registra parâmetros de requisições, caminhos completos ou valores.

use std::fs::{self, OpenOptions};
use std::io::Write;
use std::path::PathBuf;
use std::sync::Mutex;
use std::time::{SystemTime, UNIX_EPOCH};

use tauri::{AppHandle, Manager};

const MAX_BYTES: u64 = 5 * 1024 * 1024;
const KEEP: usize = 3;
static LOCK: Mutex<()> = Mutex::new(());

fn log_path(app: &AppHandle) -> Option<PathBuf> {
    Some(app.path().app_local_data_dir().ok()?.join("logs").join("findesk.log"))
}

pub fn init(app: &AppHandle) {
    if let Some(p) = log_path(app) {
        if let Some(dir) = p.parent() {
            let _ = fs::create_dir_all(dir);
        }
    }
    write(app, "FinDesk iniciado");
}

fn rotate(path: &PathBuf) {
    for i in (1..KEEP).rev() {
        let from = path.with_extension(format!("log.{i}"));
        let to = path.with_extension(format!("log.{}", i + 1));
        let _ = fs::rename(from, to);
    }
    let _ = fs::rename(path, path.with_extension("log.1"));
}

pub fn write(app: &AppHandle, message: &str) {
    let Some(path) = log_path(app) else { return };
    let _guard = LOCK.lock();
    if fs::metadata(&path).map(|m| m.len() > MAX_BYTES).unwrap_or(false) {
        rotate(&path);
    }
    let secs = SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0);
    // Uma linha por evento; caracteres de controle removidos para evitar injeção no log.
    let clean: String = message.chars().map(|c| if c.is_control() { ' ' } else { c }).take(2_000).collect();
    if let Ok(mut f) = OpenOptions::new().create(true).append(true).open(&path) {
        let _ = writeln!(f, "{secs} {clean}");
    }
}
