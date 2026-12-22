//! Métodos do módulo `documents` (espelha `engine/findesk/protocol/m_documents.py`).

pub const METHODS: &[&str] = &[
    "documents.capabilities",
    "documents.inspect",
    "documents.pdf.merge",
    "documents.pdf.split",
    "documents.pdf.extract",
    "documents.pdf.reorder",
    "documents.pdf.rotate",
    "documents.pdf.compress",
    "documents.images.to_pdf",
    "documents.text.extract",
    "documents.text.export",
    "documents.tables.extract",
    "documents.tables.export",
    "documents.ocr.extract",
    "documents.ocr.export",
    "documents.files.rename_preview",
    "documents.files.rename",
    "documents.files.organize_preview",
    "documents.files.organize",
    "documents.files.duplicates",
];
