"""Modelos de fluxo prontos. Só aparecem como disponíveis quando todas as operações existem."""

from __future__ import annotations

from typing import Any

from findesk.automations import service

TEMPLATES: list[dict[str, Any]] = [
    {
        "id": "import_sheets_folder",
        "name": "Importar planilhas que chegarem numa pasta",
        "description": "Cada CSV ou XLSX novo na pasta vira um conjunto em Planilhas, pronto para conciliar.",
        "trigger": {"kind": "folder", "extensions": [".csv", ".tsv", ".xlsx"], "stable_seconds": 10, "recursive": False},
        "needs": ["folder"],
        "steps": [{"method": "dataset.import", "label": "Importar planilha", "for_each_file": True, "params": {"path": "$file"}}],
    },
    {
        "id": "csv_to_excel",
        "name": "Converter CSV em Excel ao chegar",
        "description": "Cada CSV novo na pasta ganha uma cópia em XLSX na pasta de saída. O CSV original não é alterado.",
        "trigger": {"kind": "folder", "extensions": [".csv", ".tsv"], "stable_seconds": 10, "recursive": False},
        "needs": ["folder", "out_dir"],
        "steps": [{"method": "sheets.convert", "label": "Converter para XLSX", "params": {"paths": "$files", "out_dir_path": "$out_dir", "target": "xlsx"}}],
    },
    {
        "id": "merge_pdfs",
        "name": "Unir os PDFs que chegarem",
        "description": "Os PDFs novos de cada verificação viram um único PDF na pasta de saída. PDFs com senha são recusados; os assinados não são unidos sem confirmação.",
        "trigger": {"kind": "folder", "extensions": [".pdf"], "stable_seconds": 15, "recursive": False},
        "needs": ["folder", "out_dir"],
        "steps": [{"method": "documents.pdf.merge", "label": "Unir PDFs", "params": {"paths": "$files", "out_dir_path": "$out_dir"}}],
    },
    {
        "id": "images_to_pdf",
        "name": "Transformar fotos de comprovantes em PDF",
        "description": "Cada imagem nova (PNG ou JPG) vira um PDF em A4 na pasta de saída.",
        "trigger": {"kind": "folder", "extensions": [".png", ".jpg", ".jpeg"], "stable_seconds": 10, "recursive": False},
        "needs": ["folder", "out_dir"],
        "steps": [{"method": "documents.images.to_pdf", "label": "Imagem para PDF", "for_each_file": True, "params": {"paths": ["$file"], "out_dir_path": "$out_dir"}}],
    },
    {
        "id": "organize_by_date",
        "name": "Organizar arquivos por mês",
        "description": "Copia os arquivos novos para subpastas AAAA-MM na pasta de saída. Os originais ficam onde estão.",
        "trigger": {"kind": "folder", "extensions": [".pdf", ".csv", ".xlsx", ".png", ".jpg"], "stable_seconds": 10, "recursive": False},
        "needs": ["folder", "out_dir"],
        "steps": [
            {
                "method": "documents.files.organize",
                "label": "Copiar para pastas por mês",
                "params": {"paths": "$files", "mode": "date", "granularity": "month", "out_dir_path": "$out_dir"},
            }
        ],
    },
    {
        "id": "weekly_duplicates",
        "name": "Procurar duplicados toda semana",
        "description": "Uma vez por semana, lista os arquivos idênticos da pasta. Só informa: nada é apagado.",
        "trigger": {"kind": "schedule", "every_minutes": 10080},
        "needs": ["folder"],
        "steps": [{"method": "documents.files.duplicates", "label": "Procurar duplicados", "params": {"paths": "$files", "recursive": False}}],
    },
    {
        "id": "reconcile_after_import",
        "name": "Conciliar depois de importar",
        "description": "Cada planilha nova da pasta é importada e conciliada com a mesma configuração de uma conciliação "
        "que você escolhe. A conciliação de referência e as decisões dela não mudam.",
        "trigger": {"kind": "folder", "extensions": [".csv", ".tsv", ".xlsx"], "stable_seconds": 10, "recursive": False},
        "needs": ["folder", "base_run"],
        "steps": [
            {"method": "dataset.import", "label": "Importar planilha", "for_each_file": True, "params": {"path": "$file"}},
            {"method": "recon.rerun", "label": "Conciliar de novo", "params": {"run_id": None, "side": "right", "dataset_ids": "$prev.id"}},
        ],
    },
    {
        "id": "daily_backup",
        "name": "Backup diário",
        "description": "Todo dia às 18:00, ou na primeira abertura depois disso, cria um backup verificado dos dois ambientes na pasta de backups.",
        "trigger": {"kind": "schedule", "daily_at": "18:00"},
        "needs": [],
        "steps": [{"method": "backup.create", "label": "Criar backup", "params": {}}],
    },
]


def available_templates() -> list[dict[str, Any]]:
    out = []
    for t in TEMPLATES:
        methods = {s["method"] for s in t["steps"]}
        out.append({**t, "available": methods <= set(service.AUTOMATABLE)})
    return out
