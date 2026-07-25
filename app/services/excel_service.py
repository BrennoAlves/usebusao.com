"""Exportação e importação de horários em formato XLSX."""

import io
import re

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

from .quadro_horarios import PERIODOS

_SHEET_NAMES = {
    "uteis": "Dias Uteis",
    "sabado": "Sabado",
    "domingo": "Domingo e Feriado",
}
_SHEET_NAME_REVERSE = {v: k for k, v in _SHEET_NAMES.items()}

_HEADERS = ["Hora", "Observacao", "Nota"]

_HEADER_FONT = Font(bold=True, color="FFFFFF", size=11)
_HEADER_FILL = PatternFill(start_color="000000", end_color="000000", fill_type="solid")
_THIN_BORDER = Border(
    left=Side(style="thin"),
    right=Side(style="thin"),
    top=Side(style="thin"),
    bottom=Side(style="thin"),
)


def export_to_xlsx(horarios_grouped: dict) -> bytes:
    """Gera XLSX a partir do dict de horários agrupados por dia e retorna os bytes."""
    wb = Workbook()
    wb.remove(wb.active)

    for day_key, sheet_name in _SHEET_NAMES.items():
        ws = wb.create_sheet(title=sheet_name)
        items = horarios_grouped.get(day_key, [])

        for col_idx, header in enumerate(_HEADERS, 1):
            cell = ws.cell(row=1, column=col_idx, value=header)
            cell.font = _HEADER_FONT
            cell.fill = _HEADER_FILL
            cell.border = _THIN_BORDER
            cell.alignment = Alignment(horizontal="center")

        for row_idx, item in enumerate(items, 2):
            hora_cell = ws.cell(row=row_idx, column=1, value=item.get("hora", ""))
            hora_cell.border = _THIN_BORDER
            hora_cell.number_format = "@"  # força formato texto para não converter HH:MM

            obs_cell = ws.cell(row=row_idx, column=2, value=item.get("observacao", ""))
            obs_cell.border = _THIN_BORDER

            nota_cell = ws.cell(row=row_idx, column=3, value=item.get("nota", ""))
            nota_cell.border = _THIN_BORDER

        ws.column_dimensions["A"].width = 12
        ws.column_dimensions["B"].width = 30
        ws.column_dimensions["C"].width = 15

    output = io.BytesIO()
    wb.save(output)
    return output.getvalue()


def import_from_xlsx(file_bytes: bytes, max_rows: int = 500) -> dict:
    """Lê bytes de XLSX e retorna dict de horários agrupados por dia.

    Args:
        file_bytes: Conteúdo do arquivo XLSX em bytes.
        max_rows: Limite máximo de linhas de dados por aba (default: 500).
    """
    wb = load_workbook(io.BytesIO(file_bytes), data_only=True)

    result: dict = {periodo: [] for periodo in PERIODOS}
    hora_pattern = re.compile(r"^\d{2}:\d{2}$")

    for sheet_name, day_key in _SHEET_NAME_REVERSE.items():
        if sheet_name not in wb.sheetnames:
            continue

        ws = wb[sheet_name]

        # Limite de linhas para prevenir DoS via planilhas enormes
        data_rows = (ws.max_row or 1) - 1
        if data_rows > max_rows:
            raise ValueError(
                f"Aba '{sheet_name}' tem {data_rows} linhas de dados "
                f"(máximo permitido: {max_rows})."
            )

        for row_idx in range(2, ws.max_row + 1):
            hora_val = ws.cell(row=row_idx, column=1).value
            if hora_val is None:
                continue

            hora_str = str(hora_val).strip()
            if hasattr(hora_val, "strftime"):
                hora_str = hora_val.strftime("%H:%M")

            # normaliza "6:00" → "06:00"
            if re.match(r"^\d:\d{2}$", hora_str):
                hora_str = "0" + hora_str

            if not hora_pattern.match(hora_str):
                raise ValueError(
                    f"Hora invalida na aba '{sheet_name}', linha {row_idx}: '{hora_str}'. "
                    f"Use formato HH:MM."
                )

            obs_val = ws.cell(row=row_idx, column=2).value
            nota_val = ws.cell(row=row_idx, column=3).value

            result[day_key].append(
                {
                    "hora": hora_str,
                    "observacao": str(obs_val).strip() if obs_val else "",
                    "nota": str(nota_val).strip() if nota_val else "",
                }
            )

    return result


def compute_diff(current: dict, proposed: dict) -> dict:
    """Compara horários atuais com os propostos e retorna resumo de diferenças."""
    stats = {"adicoes": 0, "remocoes": 0, "alteracoes": 0}

    for day_key in PERIODOS:
        current_set = {item["hora"] for item in current.get(day_key, [])}
        proposed_set = {item["hora"] for item in proposed.get(day_key, [])}

        stats["adicoes"] += len(proposed_set - current_set)
        stats["remocoes"] += len(current_set - proposed_set)

        current_map = {item["hora"]: item for item in current.get(day_key, [])}
        for item in proposed.get(day_key, []):
            if item["hora"] in current_map:
                orig = current_map[item["hora"]]
                if item.get("observacao", "") != orig.get("observacao", "") or item.get(
                    "nota", ""
                ) != orig.get("nota", ""):
                    stats["alteracoes"] += 1

    return stats
