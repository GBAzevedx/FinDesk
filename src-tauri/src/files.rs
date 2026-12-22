//! Tokens opacos para arquivos escolhidos pelo usuário.
//!
//! A interface recebe apenas `{token, name, size}`. O caminho real fica aqui e
//! só é resolvido para o tipo de uso correto (entrada × saída). O motor ainda
//! revalida tudo (extensão, link simbólico/ponto de nova análise, tamanho).

use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::sync::Mutex;

use crate::{PickedFile, DOC_EXT, INPUT_EXT, SOURCE_EXT};

#[derive(Clone, Copy, PartialEq, Eq)]
pub enum TokenKind {
    Input,
    Output,
    /// Documento anexado ao assistente de IA (PDF/TXT/CSV/XLSX), somente leitura.
    Document,
    /// Arquivo de origem das ferramentas (planilhas, PDF, imagens), somente leitura.
    Source,
    /// Pasta escolhida para gravar arquivos novos (nunca sobrescreve: o motor escolhe nomes livres).
    OutputDir,
    /// Pasta autorizada para leitura (organizar documentos, automações por pasta).
    Folder,
}

#[derive(Default)]
pub struct FileTokens {
    map: Mutex<HashMap<String, (PathBuf, TokenKind)>>,
}

const MAX_TOKENS: usize = 2_000;

fn has_ext(path: &Path, allowed: &[&str]) -> bool {
    path.extension()
        .and_then(|e| e.to_str())
        .map(|e| allowed.iter().any(|a| a.eq_ignore_ascii_case(e)))
        .unwrap_or(false)
}

impl FileTokens {
    fn insert(&self, path: PathBuf, kind: TokenKind) -> String {
        let token = uuid::Uuid::new_v4().to_string();
        let mut map = self.map.lock().expect("tokens");
        if map.len() >= MAX_TOKENS {
            map.clear();
        }
        map.insert(token.clone(), (path, kind));
        token
    }

    pub fn register_input(&self, path: &Path) -> Option<PickedFile> {
        self.register_readable(path, INPUT_EXT, TokenKind::Input)
    }

    pub fn register_source(&self, path: &Path) -> Option<PickedFile> {
        self.register_readable(path, SOURCE_EXT, TokenKind::Source)
    }

    /// Pasta (saída ou leitura): absoluta, existente, não é link nem ponto de nova análise.
    pub fn register_dir(&self, path: &Path, kind: TokenKind) -> Option<(String, String)> {
        if !path.is_absolute() || !matches!(kind, TokenKind::OutputDir | TokenKind::Folder) {
            return None;
        }
        let meta = std::fs::symlink_metadata(path).ok()?;
        if !meta.is_dir() {
            return None;
        }
        let name = path
            .file_name()
            .map(|n| n.to_string_lossy().into_owned())
            .unwrap_or_else(|| path.to_string_lossy().into_owned());
        Some((self.insert(path.to_path_buf(), kind), name))
    }

    pub fn register_document(&self, path: &Path) -> Option<PickedFile> {
        self.register_readable(path, DOC_EXT, TokenKind::Document)
    }

    fn register_readable(&self, path: &Path, allowed: &[&str], kind: TokenKind) -> Option<PickedFile> {
        if !path.is_absolute() || !has_ext(path, allowed) {
            return None;
        }
        let meta = std::fs::symlink_metadata(path).ok()?;
        if !meta.is_file() {
            return None;
        }
        let name = path.file_name()?.to_string_lossy().into_owned();
        let token = self.insert(path.to_path_buf(), kind);
        Some(PickedFile {
            token,
            name,
            size: meta.len(),
        })
    }

    pub fn register_output(&self, path: &Path, ext: &str) -> Option<(String, String)> {
        if !path.is_absolute() {
            return None;
        }
        let mut path = path.to_path_buf();
        if !has_ext(&path, &[ext]) {
            path.set_extension(ext);
        }
        let name = path.file_name()?.to_string_lossy().into_owned();
        Some((self.insert(path, TokenKind::Output), name))
    }

    pub fn resolve(&self, token: &str, kind: TokenKind) -> Option<PathBuf> {
        let map = self.map.lock().expect("tokens");
        map.get(token).filter(|(_, k)| *k == kind).map(|(p, _)| p.clone())
    }
}

/// Nome sugerido no diálogo de salvar: sem separadores de caminho nem caracteres reservados.
pub fn sanitize_file_name(name: &str, ext: &str) -> String {
    let base: String = name
        .chars()
        .map(|c| if c.is_control() || r#"<>:"/\|?*"#.contains(c) { '_' } else { c })
        .take(120)
        .collect();
    let base = base.trim().trim_matches('.');
    let base = if base.is_empty() { "relatorio" } else { base };
    if base.to_ascii_lowercase().ends_with(&format!(".{ext}")) {
        base.to_string()
    } else {
        format!("{base}.{ext}")
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn sanitizes_names() {
        assert_eq!(sanitize_file_name("..\\..\\x:y", "pdf"), "_.._x_y.pdf");
        assert_eq!(sanitize_file_name("Relatório.XLSX", "xlsx"), "Relatório.XLSX");
        assert_eq!(sanitize_file_name("   ", "csv"), "relatorio.csv");
    }

    #[test]
    fn tokens_are_bound_to_kind() {
        let t = FileTokens::default();
        let (tok, _) = t.register_output(Path::new("C:\\saida\\r"), "pdf").unwrap();
        assert!(t.resolve(&tok, TokenKind::Input).is_none());
        assert_eq!(t.resolve(&tok, TokenKind::Output).unwrap(), PathBuf::from("C:\\saida\\r.pdf"));
        assert!(t.resolve("inexistente", TokenKind::Output).is_none());
    }

    #[test]
    fn dirs_must_exist_and_be_dirs() {
        let t = FileTokens::default();
        let tmp = std::env::temp_dir();
        let (tok, _) = t.register_dir(&tmp, TokenKind::OutputDir).unwrap();
        assert!(t.resolve(&tok, TokenKind::Folder).is_none());
        assert_eq!(t.resolve(&tok, TokenKind::OutputDir).unwrap(), tmp);
        assert!(t.register_dir(&tmp.join("nao-existe-findesk-xyz"), TokenKind::Folder).is_none());
        assert!(t.register_dir(Path::new("relativo"), TokenKind::Folder).is_none());
        assert!(t.register_dir(&tmp, TokenKind::Input).is_none());
    }
}
