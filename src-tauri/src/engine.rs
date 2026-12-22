//! Ciclo de vida do motor Python (processo filho com stdin/stdout JSON-lines).

use std::io::{BufRead, BufReader, Write};
use std::path::PathBuf;
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::{Arc, Mutex};
use std::thread;
use std::time::{Duration, Instant};

use serde_json::{json, Value};
use tauri::{AppHandle, Emitter, Manager};

use crate::logging;

#[derive(Clone, Copy, PartialEq, Eq)]
enum Status {
    Starting,
    Ready,
    Crashed,
    Unavailable,
}

impl Status {
    fn as_str(self) -> &'static str {
        match self {
            Status::Starting => "starting",
            Status::Ready => "ready",
            Status::Crashed => "crashed",
            Status::Unavailable => "unavailable",
        }
    }
}

struct Inner {
    child: Option<Child>,
    stdin: Option<ChildStdin>,
    status: Status,
    /// Incrementado a cada início; leitores antigos não alteram o estado atual.
    generation: u64,
}

pub struct Engine {
    inner: Arc<Mutex<Inner>>,
}

impl Default for Engine {
    fn default() -> Self {
        Self {
            inner: Arc::new(Mutex::new(Inner {
                child: None,
                stdin: None,
                status: Status::Starting,
                generation: 0,
            })),
        }
    }
}

/// Caminho FIXO do motor. Nunca vem da interface nem de configuração editável.
fn engine_command(app: &AppHandle, data_dir: &PathBuf) -> Option<Command> {
    #[cfg(debug_assertions)]
    {
        // Desenvolvimento: venv do repositório.
        let root = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("..").join("engine");
        let python = root.join(".venv").join("Scripts").join("python.exe");
        if python.is_file() {
            let mut cmd = Command::new(python);
            cmd.args(["-m", "findesk", "--data-dir"]).arg(data_dir).current_dir(root);
            return Some(cmd);
        }
    }
    let exe = app.path().resource_dir().ok()?.join("engine").join("findesk-engine.exe");
    if !exe.is_file() {
        return None;
    }
    let mut cmd = Command::new(exe);
    cmd.arg("--data-dir").arg(data_dir);
    Some(cmd)
}

impl Engine {
    fn set_status(&self, app: &AppHandle, status: Status) {
        self.inner.lock().expect("estado do motor").status = status;
        let _ = app.emit("engine://message", json!({"type": "bridge", "status": status.as_str()}));
    }

    pub fn broadcast_status(&self, app: &AppHandle) {
        let status = self.inner.lock().expect("estado do motor").status;
        let _ = app.emit("engine://message", json!({"type": "bridge", "status": status.as_str()}));
    }

    pub fn start(&self, app: &AppHandle) {
        let Ok(data_dir) = app.path().app_local_data_dir().map(|d| d.join("data")) else {
            self.set_status(app, Status::Unavailable);
            return;
        };
        if std::fs::create_dir_all(&data_dir).is_err() {
            self.set_status(app, Status::Unavailable);
            return;
        }
        let Some(mut cmd) = engine_command(app, &data_dir) else {
            logging::write(app, "motor não encontrado no pacote");
            self.set_status(app, Status::Unavailable);
            return;
        };
        cmd.stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::piped());
        cmd.env("PYTHONIOENCODING", "utf-8").env("PYTHONUTF8", "1");
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            const CREATE_NO_WINDOW: u32 = 0x0800_0000;
            cmd.creation_flags(CREATE_NO_WINDOW);
        }
        let mut child = match cmd.spawn() {
            Ok(c) => c,
            Err(e) => {
                logging::write(app, &format!("falha ao iniciar o motor: {}", e.kind()));
                self.set_status(app, Status::Unavailable);
                return;
            }
        };
        let stdout = child.stdout.take();
        let stderr = child.stderr.take();
        let generation = {
            let mut inner = self.inner.lock().expect("estado do motor");
            inner.generation += 1;
            inner.stdin = child.stdin.take();
            inner.child = Some(child);
            inner.status = Status::Starting;
            inner.generation
        };
        self.broadcast_status(app);

        if let Some(out) = stdout {
            let app = app.clone();
            let inner = Arc::clone(&self.inner);
            thread::spawn(move || {
                for line in BufReader::new(out).lines() {
                    let Ok(line) = line else { break };
                    let Ok(msg) = serde_json::from_str::<Value>(&line) else { continue };
                    if msg.get("type").and_then(Value::as_str) == Some("ready") {
                        if let Ok(mut i) = inner.lock() {
                            if i.generation == generation {
                                i.status = Status::Ready;
                            }
                        }
                        let _ = app.emit("engine://message", json!({"type": "bridge", "status": "ready"}));
                    }
                    let _ = app.emit("engine://message", msg);
                }
                // stdout fechou: o processo terminou.
                let mut i = inner.lock().expect("estado do motor");
                if i.generation == generation {
                    i.status = Status::Crashed;
                    i.stdin = None;
                    if let Some(mut c) = i.child.take() {
                        let _ = c.wait();
                    }
                    drop(i);
                    logging::write(&app, "motor encerrado");
                    let _ = app.emit("engine://message", json!({"type": "bridge", "status": "crashed"}));
                }
            });
        }
        if let Some(err) = stderr {
            // O motor já registra rastros sanitizados (sem mensagens de exceção nem dados).
            let app = app.clone();
            thread::spawn(move || {
                for line in BufReader::new(err).lines().map_while(Result::ok) {
                    logging::write(&app, &format!("[motor] {line}"));
                }
            });
        }
    }

    pub fn send(&self, envelope: &Value) -> std::io::Result<()> {
        let mut inner = self.inner.lock().expect("estado do motor");
        if inner.status != Status::Ready {
            return Err(std::io::Error::new(std::io::ErrorKind::NotConnected, "motor indisponível"));
        }
        let stdin = inner
            .stdin
            .as_mut()
            .ok_or_else(|| std::io::Error::new(std::io::ErrorKind::NotConnected, "sem stdin"))?;
        let mut line = serde_json::to_vec(envelope)?;
        line.push(b'\n');
        stdin.write_all(&line)?;
        stdin.flush()
    }

    /// Pede encerramento ordenado; após 3 s, encerra à força.
    pub fn shutdown(&self) {
        let mut inner = self.inner.lock().expect("estado do motor");
        inner.generation += 1;
        if let Some(stdin) = inner.stdin.as_mut() {
            let _ = stdin.write_all(b"{\"v\":1,\"id\":\"shutdown\",\"method\":\"$shutdown\"}\n");
            let _ = stdin.flush();
        }
        inner.stdin = None;
        if let Some(mut child) = inner.child.take() {
            let deadline = Instant::now() + Duration::from_secs(3);
            while Instant::now() < deadline {
                if let Ok(Some(_)) = child.try_wait() {
                    return;
                }
                thread::sleep(Duration::from_millis(50));
            }
            let _ = child.kill();
            let _ = child.wait();
        }
    }

    pub fn restart(&self, app: &AppHandle) {
        self.shutdown();
        self.set_status(app, Status::Starting);
        self.start(app);
    }
}
