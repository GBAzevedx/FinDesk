"""Métodos do protocolo do módulo `sheets` (Planilhas: importação estendida e ferramentas). Ver protocol/base.py.

Nenhum método recebe caminhos da interface: ``paths``/``path``/``out_path``/``out_dir_path`` são
preenchidos pela camada desktop (Rust/ponte) a partir de tokens. Os originais nunca são alterados.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field

from findesk.core.cancel import Progress
from findesk.core.errors import ValidationError
from findesk.ingestion.reader import ReadOptions
from findesk.protocol.base import _P, Empty, Method, path_field, paths_field
from findesk.services import datasets
from findesk.services.workspace import WorkspaceView
from findesk.sheets import export as sx
from findesk.sheets import service, templates

CsvEncoding = Literal["utf-8-sig", "utf-8", "cp1252"]
CsvDelimiter = Literal[";", ",", "\t", "|"]


class SheetReadOptions(_P):
    encoding: Literal["auto", "utf-8", "utf-8-sig", "cp1252", "utf-16"] = "auto"
    delimiter: Literal["auto", ",", ";", "\t", "|"] = "auto"
    sheet: str | None = Field(default=None, max_length=255)
    header_row: int = Field(default=1, ge=0, le=1000)
    custom_headers: list[str] | None = Field(default=None, max_length=512)

    def to_options(self) -> ReadOptions:
        return ReadOptions(
            encoding=self.encoding, delimiter=self.delimiter, sheet=self.sheet, header_row=self.header_row, custom_headers=self.custom_headers
        )


class InspectParams(_P):
    path: str = path_field()
    options: SheetReadOptions = Field(default_factory=SheetReadOptions)


class InspectManyParams(_P):
    paths: list[str] = paths_field()
    options: SheetReadOptions = Field(default_factory=SheetReadOptions)


class ImportItem(_P):
    options: SheetReadOptions = Field(default_factory=SheetReadOptions)
    sheets: Literal["all"] | list[str] | None = None
    name: str | None = Field(default=None, max_length=120)


class ImportParams(_P):
    paths: list[str] = paths_field()
    # Mesma ordem dos arquivos; itens ausentes usam as opções padrão (detecção automática).
    items: list[ImportItem] = Field(default_factory=list, max_length=200)


class DatasetIdParams(_P):
    dataset_id: int


class OperationParams(_P):
    operation: str = Field(min_length=1, max_length=40)
    params: dict[str, Any]


class PreviewParams(OperationParams):
    sample_rows: int = Field(default=50, ge=1, le=500)


class CsvOptions(_P):
    encoding: CsvEncoding = "utf-8-sig"
    delimiter: CsvDelimiter = ";"
    number_style: Literal["br", "us"] = "br"


class RunParams(OperationParams):
    output_name: str | None = Field(default=None, max_length=120)
    # Exportação opcional logo após executar: arquivo único (resultado principal) ou pasta (todos).
    out_path: str | None = Field(default=None, max_length=4096)
    out_dir_path: str | None = Field(default=None, max_length=4096)
    export_kind: Literal["xlsx", "csv", "pdf"] = "xlsx"
    csv: CsvOptions = Field(default_factory=CsvOptions)


class ExportParams(_P):
    dataset_id: int
    kind: Literal["xlsx", "csv", "pdf"]
    out_path: str = path_field()
    csv: CsvOptions = Field(default_factory=CsvOptions)


class ExportManyParams(_P):
    dataset_ids: list[int] = Field(min_length=1, max_length=200)
    kind: Literal["xlsx", "csv", "pdf"]
    out_dir_path: str = path_field()
    csv: CsvOptions = Field(default_factory=CsvOptions)


class ConvertParams(_P):
    paths: list[str] = paths_field()
    out_dir_path: str = path_field()
    target: Literal["xlsx", "csv"]
    options: SheetReadOptions = Field(default_factory=SheetReadOptions)
    csv: CsvOptions = Field(default_factory=CsvOptions)
    all_sheets: bool = False


class TemplateListParams(_P):
    operation: str | None = Field(default=None, max_length=40)


class TemplateSaveParams(_P):
    id: int | None = None
    name: str = Field(min_length=1, max_length=120)
    operation: str = Field(min_length=1, max_length=40)
    params: dict[str, Any]


class TemplateIdParams(_P):
    id: int


def _inspect(ws: WorkspaceView, p: InspectParams, prog: Progress) -> Any:
    return datasets.inspect_files([p.path], p.options.to_options(), prog)[0]


def _import(ws: WorkspaceView, p: ImportParams, prog: Progress) -> Any:
    if len(p.items) > len(p.paths):
        raise ValidationError("Há mais configurações do que arquivos.", code="invalid_params")
    items = []
    for i, path in enumerate(p.paths):
        it = p.items[i] if i < len(p.items) else ImportItem()
        items.append({"path": path, "options": it.options.to_options(), "sheets": it.sheets, "name": it.name})
    return datasets.import_files(ws.db(), items, prog)


def _run(ws: WorkspaceView, p: RunParams, prog: Progress) -> Any:
    if p.out_path and p.out_dir_path:
        raise ValidationError("Escolha um arquivo ou uma pasta de destino, não os dois.", code="invalid_params")
    db = ws.db()
    result = service.run(db, p.operation, p.params, prog, output_name=p.output_name)
    ids = [o["dataset_id"] for o in result["outputs"] if o["dataset_id"] is not None]
    csv_opts = {"encoding": p.csv.encoding, "delimiter": p.csv.delimiter, "number_style": p.csv.number_style}
    if p.out_path and ids:
        kind = p.out_path.rsplit(".", 1)[-1].lower()
        if kind not in ("xlsx", "csv", "pdf"):
            raise ValidationError("Extensão de saída não permitida.", code="unsupported_extension")
        result["files"] = [sx.export_dataset(db, ids[0], kind, p.out_path, prog, **csv_opts)]  # type: ignore[arg-type]
    elif p.out_dir_path and ids:
        result["files"] = sx.export_to_dir(db, ids, p.export_kind, p.out_dir_path, prog, **csv_opts)  # type: ignore[arg-type]
    return result


def _export(ws: WorkspaceView, p: ExportParams, prog: Progress) -> Any:
    return sx.export_dataset(ws.db(), p.dataset_id, p.kind, p.out_path, prog, encoding=p.csv.encoding, delimiter=p.csv.delimiter, number_style=p.csv.number_style)


def _export_many(ws: WorkspaceView, p: ExportManyParams, prog: Progress) -> Any:
    files = sx.export_to_dir(
        ws.db(), p.dataset_ids, p.kind, p.out_dir_path, prog, encoding=p.csv.encoding, delimiter=p.csv.delimiter, number_style=p.csv.number_style
    )
    return {"files": files}


def _convert(ws: WorkspaceView, p: ConvertParams, prog: Progress) -> Any:
    return sx.convert_files(
        p.paths, p.target, p.out_dir_path, p.options.to_options(), prog, encoding=p.csv.encoding, delimiter=p.csv.delimiter, all_sheets=p.all_sheets
    )


def _template_save(ws: WorkspaceView, p: TemplateSaveParams, _: Progress) -> Any:
    if p.operation not in service.OPS:
        raise ValidationError("Operação desconhecida.", code="unknown_operation")
    # Revalida os parâmetros (sem exigir os conjuntos, que são escolhidos ao reaplicar).
    service.parse_params(p.operation, {**templates.strip_sources(p.params), **_dummy_sources(p.operation)})
    return templates.save_template(ws.db(), p.name, p.operation, p.params, p.id)


def _dummy_sources(operation: str) -> dict[str, Any]:
    if operation == "merge":
        return {"dataset_ids": [1, 2]}
    if operation in ("compare", "lookup"):
        return {"left_id": 1, "right_id": 2}
    return {"dataset_id": 1}


METHODS: dict[str, Method] = {
    "sheets.catalog": Method(Empty, lambda ws, p, _: service.catalog()),
    "sheets.inspect": Method(InspectParams, _inspect, long_running=True),
    "sheets.inspect_many": Method(InspectManyParams, lambda ws, p, prog: datasets.inspect_files(p.paths, p.options.to_options(), prog), long_running=True),
    "sheets.import": Method(ImportParams, _import, long_running=True),
    "sheets.profile": Method(DatasetIdParams, lambda ws, p, prog: service.profile_dataset(ws.db(), p.dataset_id, prog), long_running=True),
    "sheets.preview": Method(PreviewParams, lambda ws, p, prog: service.preview(ws.db(), p.operation, p.params, prog, sample_rows=p.sample_rows), long_running=True),
    "sheets.run": Method(RunParams, _run, long_running=True),
    "sheets.export": Method(ExportParams, _export, long_running=True),
    "sheets.export_many": Method(ExportManyParams, _export_many, long_running=True),
    "sheets.convert": Method(ConvertParams, _convert, long_running=True),
    "sheets.template.list": Method(TemplateListParams, lambda ws, p, _: templates.list_templates(ws.db(), p.operation)),
    "sheets.template.save": Method(TemplateSaveParams, _template_save),
    "sheets.template.delete": Method(TemplateIdParams, lambda ws, p, _: templates.delete_template(ws.db(), p.id)),
    "sheets.dataset.delete": Method(DatasetIdParams, lambda ws, p, _: service.delete_derived(ws.db(), p.dataset_id)),
}
