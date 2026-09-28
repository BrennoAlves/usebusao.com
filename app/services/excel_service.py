"""Exportação e importação de horários em formato XLSX."""

import io
import re

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

from ..utils.texto import chave_canonica
from .quadro_horarios import DIAS_CURTO, PERIODOS

_SHEET_NAMES = {
    "uteis": "Dias Uteis",
    "sabado": "Sabado",
    "domingo": "Domingo e Feriado",
}
_SHEET_NAME_REVERSE = {v: k for k, v in _SHEET_NAMES.items()}

_HEADERS = ["Hora", "Observacao", "Nota"]
# Só a aba de dias úteis tem a coluna "Dias": saída que não roda os cinco
# dias ("seg, sex"). Vazia = todos. Planilha antiga, sem a coluna, continua
# valendo.
_HEADER_DIAS = "Dias"
_DIAS_UTEIS = (0, 1, 2, 3, 4)
# "seg" → 0 ... "sex" → 4, na grafia de ``chave_canonica`` ("Terça" → "terca").
_DIA_DO_PREFIXO = {chave_canonica(DIAS_CURTO[d]): d for d in _DIAS_UTEIS}
# Palavras entre os dias: "seg e sex" é lista, "seg a qua" é intervalo, e o
# "-feira" de "sexta-feira" não acrescenta nada.
_LISTA = {"e"}
_INTERVALO = {"a", "ate", "ao"}
_SUFIXOS = {"feira", "feiras"}


def _dias_parciais(dias) -> list[int] | None:
    """Os dias úteis de uma saída parcial, ou None se ela roda os cinco."""
    dias = sorted({d for d in dias or () if d in _DIAS_UTEIS})
    return dias if dias and len(dias) < len(_DIAS_UTEIS) else None


def _formatar_dias(dias) -> str:
    """``[0, 4]`` → ``"seg, sex"``; saída de todos os dias úteis → ``""``."""
    parciais = _dias_parciais(dias)
    return ", ".join(DIAS_CURTO[d] for d in parciais) if parciais else ""


def _ler_dias(texto, sheet_name: str, row_idx: int) -> list[int] | None:
    """Lê a coluna Dias: ``"seg, sex"``, ``"seg e sex"``, ``"seg a qua"``, ``"Terça"``...

    Dia avulso, lista e intervalo, por extenso ou abreviado. Intervalo sem uma
    das pontas, ou de trás para a frente ("sex a seg"), é recusado.
    """
    if texto is None or not str(texto).strip():
        return None

    def invalido() -> ValueError:
        return ValueError(
            f"Dias invalidos na aba '{sheet_name}', linha {row_idx}: '{texto}'. "
            f"Use seg, ter, qua, qui e sex, separados por virgula ou em intervalo (seg a qua)."
        )

    dias: set[int] = set()
    anterior: int | None = None
    em_intervalo = False
    for palavra in chave_canonica(str(texto)).split("-"):
        if palavra in _LISTA or palavra in _SUFIXOS:
            continue
        if palavra in _INTERVALO:
            if anterior is None or em_intervalo:
                raise invalido()
            em_intervalo = True
            continue
        dia = _DIA_DO_PREFIXO.get(palavra[:3])
        if dia is None:
            raise invalido()
        if em_intervalo:
            if dia < anterior:
                raise invalido()
            dias.update(range(anterior, dia + 1))
            em_intervalo = False
        dias.add(dia)
        anterior = dia
    if em_intervalo:
        raise invalido()
    return _dias_parciais(dias)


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
        headers = _HEADERS + [_HEADER_DIAS] if day_key == "uteis" else _HEADERS

        for col_idx, header in enumerate(headers, 1):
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

            if day_key == "uteis":
                dias_cell = ws.cell(row=row_idx, column=4, value=_formatar_dias(item.get("dias")))
                dias_cell.border = _THIN_BORDER

        ws.column_dimensions["A"].width = 12
        ws.column_dimensions["B"].width = 30
        ws.column_dimensions["C"].width = 15
        ws.column_dimensions["D"].width = 18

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

            item = {
                "hora": hora_str,
                "observacao": str(obs_val).strip() if obs_val else "",
                "nota": str(nota_val).strip() if nota_val else "",
            }
            if day_key == "uteis":
                dias = _ler_dias(ws.cell(row=row_idx, column=4).value, sheet_name, row_idx)
                if dias:
                    item["dias"] = dias
            result[day_key].append(item)

    return result
