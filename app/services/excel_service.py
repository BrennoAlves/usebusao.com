"""Exportação e importação de horários em formato XLSX."""

import io
import re
import unicodedata
from collections import defaultdict

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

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
# "seg" → 0 ... "sex" → 4, sem acento, para ler "Terça" e "sexta-feira".
_DIA_DO_PREFIXO = {
    unicodedata.normalize("NFKD", DIAS_CURTO[d]).encode("ascii", "ignore").decode(): d
    for d in _DIAS_UTEIS
}


def _dias_parciais(dias) -> list[int] | None:
    """Os dias úteis de uma saída parcial, ou None se ela roda os cinco."""
    dias = sorted({d for d in dias or () if d in _DIAS_UTEIS})
    return dias if dias and len(dias) < len(_DIAS_UTEIS) else None


def _formatar_dias(dias) -> str:
    """``[0, 4]`` → ``"seg, sex"``; saída de todos os dias úteis → ``""``."""
    parciais = _dias_parciais(dias)
    return ", ".join(DIAS_CURTO[d] for d in parciais) if parciais else ""


def _ler_dias(texto, sheet_name: str, row_idx: int) -> list[int] | None:
    """``"seg, sex"``, ``"seg e sex"`` ou ``"segunda, quarta e sexta-feira"`` → dias."""
    if texto is None or not str(texto).strip():
        return None
    normalizado = unicodedata.normalize("NFKD", str(texto)).encode("ascii", "ignore").decode()
    dias = set()
    for palavra in re.split(r"[,;/]|\s+e\s+|\s+", normalizado.lower()):
        if not palavra:
            continue
        dia = _DIA_DO_PREFIXO.get(palavra[:3])
        if dia is None:
            raise ValueError(
                f"Dias invalidos na aba '{sheet_name}', linha {row_idx}: '{texto}'. "
                f"Use seg, ter, qua, qui e sex separados por virgula."
            )
        dias.add(dia)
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


def _assinatura(item: dict) -> tuple:
    """O que distingue duas saídas na mesma hora: sentido, nota e dias."""
    return (
        item.get("observacao") or "",
        item.get("nota") or "",
        tuple(_dias_parciais(item.get("dias")) or ()),
    )


def compute_diff(current: dict, proposed: dict) -> dict:
    """Compara horários atuais com os propostos e retorna resumo de diferenças.

    A comparação é por hora, em lista: a mesma hora pode sair dos dois
    sentidos. Saída igual em sentido, nota e dias não conta; na mesma hora, o
    que mudou em algum deles é alteração, e o que sobra de um lado é adição
    ou remoção.
    """
    stats = {"adicoes": 0, "remocoes": 0, "alteracoes": 0}

    for day_key in PERIODOS:
        atuais: dict[str, list[tuple]] = defaultdict(list)
        propostos: dict[str, list[tuple]] = defaultdict(list)
        for item in current.get(day_key, []):
            atuais[item["hora"]].append(_assinatura(item))
        for item in proposed.get(day_key, []):
            propostos[item["hora"]].append(_assinatura(item))

        for hora in atuais.keys() | propostos.keys():
            restantes = list(propostos.get(hora, []))
            sobra = []
            for assinatura in atuais.get(hora, []):
                if assinatura in restantes:
                    restantes.remove(assinatura)
                else:
                    sobra.append(assinatura)
            alteradas = min(len(sobra), len(restantes))
            stats["alteracoes"] += alteradas
            stats["remocoes"] += len(sobra) - alteradas
            stats["adicoes"] += len(restantes) - alteradas

    return stats
