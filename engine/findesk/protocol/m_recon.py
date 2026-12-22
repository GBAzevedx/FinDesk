"""Métodos do protocolo do módulo `recon` (extensões da conciliação). Ver protocol/base.py.

Os métodos de núcleo (``recon.run``, ``recon.groups``, ``recon.group``, ``recon.decide`` e
``export.run``) continuam em ``methods.py``. Aqui ficam só os novos:

* ``recon.export`` — relatório com opções (codificação e separador do CSV, folha de registros),
  validado após a gravação. A interface envia ``out_file`` (token de saída), que o shell
  converte em ``out_path``.
* ``recon.note.add`` — observação manual por grupo (trilha somente inserção).
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field, field_validator

from findesk.core.cancel import Progress
from findesk.protocol.base import _P, Method, path_field
from findesk.reporting.recon_report import export_report
from findesk.services import recon
from findesk.services.workspace import WorkspaceView


class ReconExportParams(_P):
    run_id: int
    kind: Literal["xlsx", "pdf", "csv"]
    out_path: str = path_field()
    overwrite: bool = False
    csv_encoding: Literal["utf-8-sig", "utf-8", "cp1252"] = "utf-8-sig"
    csv_delimiter: Literal[";", ",", "\t"] = ";"
    include_records: bool = True
    pdf_max_rows: int = Field(default=2000, ge=50, le=20_000)


class NoteParams(_P):
    run_id: int
    group_no: int
    note: str = Field(min_length=1, max_length=recon.NOTE_MAX)


class RerunParams(_P):
    run_id: int
    side: Literal["left", "right"]
    dataset_ids: list[int] = Field(min_length=1, max_length=recon.RERUN_MAX_DATASETS)

    @field_validator("dataset_ids", mode="before")
    @classmethod
    def _one_or_many(cls, v: Any) -> Any:
        # O passo anterior da automação devolve um id (uma importação) ou uma lista (uma por arquivo).
        return [v] if isinstance(v, int) else v


def _export(ws: WorkspaceView, p: ReconExportParams, prog: Progress) -> dict[str, Any]:
    return export_report(
        ws.db(),
        p.run_id,
        p.kind,
        p.out_path,
        overwrite=p.overwrite,
        csv_encoding=p.csv_encoding,
        csv_delimiter=p.csv_delimiter,
        include_records=p.include_records,
        pdf_max_rows=p.pdf_max_rows,
        progress=prog,
    )


METHODS: dict[str, Method] = {
    "recon.export": Method(ReconExportParams, _export, long_running=True),
    "recon.note.add": Method(NoteParams, lambda ws, p, _: recon.add_note(ws.db(), p.run_id, p.group_no, p.note)),
    "recon.rerun": Method(RerunParams, lambda ws, p, prog: recon.rerun_with(ws.db(), p.run_id, p.side, p.dataset_ids, prog), long_running=True),
}
