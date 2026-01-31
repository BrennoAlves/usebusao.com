"""
Constants used by scrapers.
Centralizes magic numbers, regex patterns, and filter lists.
"""

# PDF Parsing Tolerances
# Used to determine if elements are on the same line or column
PDF_COLUMN_X_TOLERANCE = 100
PDF_LINE_Y_TOLERANCE = 15
PDF_WORD_X_TOLERANCE = 1  # Stricter tolerance to avoid merging close words

# Header Keywords
HEADER_SEG_SEX = ['SEGUNDA', 'SEG', 'SEGUNDA,', 'SEXTA-FEIRA', 'SEXTA-FEIRAS']
HEADER_SABADO = ['SÁBADO', 'SABADO', 'SAB', 'SÁBADOS']
HEADER_DOMINGO = ['DOMINGO', 'DOM', 'DOMINGOS']

# Side Labels
LABEL_SAIDA = ['SAÍDA', 'SAIDA']

# Terms that indicate announcement/informational lines (to be skipped)
SKIP_LINE_TERMS = [
    'prezados', 'prezado', 'usuários', 'usuarios', 'informamos',
    'a partir do dia', 'passará a vigorar', 'passara a vigorar',
    'novo quadro', 'confira as alterações', 'confira as alteracoes',
    'alterações abaixo', 'alteracoes abaixo', 'atenção', 'atencao',
    'comunicado', 'aviso', 'importante', 'informativo',
    'última versão', 'ultima versao', 'versão', 'versao',
    'clique no link', 'clique aqui', 'acesse', 'descontinuada',
    'será descontinuada', 'sera descontinuada',
]

# Terms to blacklist from observations
# Annotation detection (notes adjacent to times in PDFs)
ANNOTATION_X_MAX_GAP = 5   # Max horizontal distance (PDF points) between time and annotation
ANNOTATION_Y_TOLERANCE = 3  # Vertical tolerance for same-line detection

# Terms to blacklist from observations
OBSERVATION_BLACKLIST = [
    "PARA SABER QUAIS OUTRAS LINHAS",
    "ACESSE O LINK",
    "CONSULTE OS HORÁRIOS",
]
