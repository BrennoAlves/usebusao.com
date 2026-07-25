"""
Constants used by scrapers.
Centralizes magic numbers, regex patterns, and filter lists.
"""

from datetime import date

# Rotas ignoradas temporariamente no scraping (atualização manual ativa).
# Formato: numero da rota -> data de expiração (inclusive).
# Após a data, o scraper volta a processar a rota normalmente.
SKIP_ROUTES: dict[str, date] = {
    "130": date(2026, 3, 22),  # Horário novo do Instagram; PDF desatualizado
}

# PDF Parsing Tolerances
PDF_WORD_X_TOLERANCE = 1  # Stricter tolerance to avoid merging close words

# Header Keywords
HEADER_SEG_SEX = ["SEGUNDA", "SEG", "SEGUNDA,", "SEXTA-FEIRA", "SEXTA-FEIRAS"]
HEADER_SABADO = ["SÁBADO", "SABADO", "SAB", "SÁBADOS"]
HEADER_DOMINGO = ["DOMINGO", "DOM", "DOMINGOS"]

# Side Labels
LABEL_SAIDA = ["SAÍDA", "SAIDA"]

# Trechos que marcam uma linha do PDF como parte do quadro de horários
# (cabeçalho de dia ou rótulo de lado), e não como título ou observação.
SCHEDULE_TERMS = [
    "SEG A SEX",
    "SEGUNDA",
    "SÁBADO",
    "SABADO",
    "DOMINGO",
    "SAÍDA DA",
    "SAIDA DA",
    "SAÍDA DO",
    "SAIDA DO",
    "FERIADO",
]

# Terms that indicate announcement/informational lines (to be skipped)
SKIP_LINE_TERMS = [
    "prezados",
    "prezado",
    "usuários",
    "usuarios",
    "informamos",
    "a partir do dia",
    "passará a vigorar",
    "passara a vigorar",
    "novo quadro",
    "confira as alterações",
    "confira as alteracoes",
    "alterações abaixo",
    "alteracoes abaixo",
    "atenção",
    "atencao",
    "comunicado",
    "aviso",
    "importante",
    "informativo",
    "última versão",
    "ultima versao",
    "versão",
    "versao",
    "clique no link",
    "clique aqui",
    "acesse",
    "descontinuada",
    "será descontinuada",
    "sera descontinuada",
]

# Terms to blacklist from observations
OBSERVATION_BLACKLIST = [
    "PARA SABER QUAIS OUTRAS LINHAS",
    "ACESSE O LINK",
    "CONSULTE OS HORÁRIOS",
]

# Note detection tolerances (for inline time annotations like "EL/EST")
PDF_NOTE_Y_TOLERANCE = 5  # Max vertical distance to consider same line
PDF_NOTE_X_MAX_DISTANCE = 80  # Max horizontal distance to the right of a time

# Words to ignore when looking for inline notes (headers, labels, etc.)
NOTE_IGNORE_WORDS = (
    HEADER_SEG_SEX
    + HEADER_SABADO
    + HEADER_DOMINGO
    + LABEL_SAIDA
    + [
        "SAÍDA",
        "SAIDA",
        "DA",
        "DO",
        "DE",
        "E",
        "A",
        "À",
        "CIDADE",
        "TREVO",
        "BAIRRO",
        "FERIADO",
        "FERIADOS",
        "LINHA",
        "HORÁRIO",
        "HORARIO",
        "QUADRO",
        "OBS",
        "OBS.",
        "TEL",
        "TELS",
        "SITE",
        "EMAIL",
        "WWW",
        "LEGENDAS:",
        "LEGENDA:",
        "LEGENDA",
        "LEGENDAS",
    ]
)

# Footer markers that indicate end of useful legend content
FOOTER_MARKERS = ["TEL", "TELS", "SITE", "WWW", "@", ".COM", "E-MAIL"]
