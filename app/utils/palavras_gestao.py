"""Lista de palavras para códigos de gestão de posts de adoção."""

import random

from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

# ~220 palavras comuns em PT, sem acentos, fáceis de lembrar e digitar.
PALAVRAS = [
    "girassol", "borboleta", "nuvem", "estrela", "cachoeira",
    "coruja", "foguete", "diamante", "pinguim", "oceano",
    "floresta", "castelo", "melodia", "pintura", "violeta",
    "trovao", "lagarto", "pantera", "montanha", "arcoiris",
    "sorriso", "planeta", "cometa", "jardim", "cristal",
    "passaro", "horizonte", "brisa", "colibri", "cascata",
    "farol", "veleiro", "ancora", "bussola", "tempero",
    "canela", "orvalho", "neblina", "relampago", "margarida",
    "tulipa", "cravo", "jasmin", "lavanda", "hortela",
    "alecrim", "manjericao", "camomila", "gengibre", "acafrao",
    "abacaxi", "morango", "cereja", "amora", "pitanga",
    "jabuticaba", "maracuja", "goiaba", "caju", "manga",
    "papagaio", "tucano", "beija-flor", "andorinha", "gaivota",
    "falcao", "aguia", "pelicano", "flamingo", "cisne",
    "golfinho", "baleia", "tartaruga", "cavalo", "coelho",
    "raposa", "lontra", "foca", "panda", "koala",
    "canguru", "girafa", "elefante", "tigre", "leao",
    "gazela", "camelo", "zebra", "rinoceronte", "hipopotamo",
    "joaninha", "libelula", "vagalume", "grilo", "cigarra",
    "formiga", "abelha", "besouro", "louva-deus", "caracol",
    "samambaia", "bambu", "cacto", "palmeira", "carvalho",
    "cedro", "ipê", "jacaranda", "mogno", "peroba",
    "safira", "esmeralda", "rubi", "topazio", "ametista",
    "opala", "jade", "perola", "turquesa", "quartzo",
    "tornado", "ciclone", "aurora", "eclipse", "constelacao",
    "galaxia", "nebulosa", "meteoro", "asteroide", "saturno",
    "netuno", "mercurio", "jupiter", "marte", "venus",
    "urano", "plutao", "orion", "sirius", "polaris",
    "tambor", "flauta", "violino", "piano", "harpa",
    "guitarra", "pandeiro", "gaita", "trompete", "clarinete",
    "castanha", "amendoa", "pistache", "noz", "avela",
    "baunilha", "chocolate", "caramelo", "framboesa", "mirtilo",
    "limao", "tangerina", "romã", "figo", "damasco",
    "pirata", "tesouro", "timao", "pergaminho", "lanterna",
    "compasso", "luneta", "catalejo", "ampulheta", "pendulo",
    "mosaico", "vitral", "tapete", "bordado", "origami",
    "aquarela", "pastel", "gravura", "escultura", "mural",
    "sereia", "fenix", "dragao", "unicornio", "grifo",
    "centauro", "pegaso", "minotauro", "esfinge", "quimera",
    "samba", "valsa", "tango", "bolero", "forró",
    "ciranda", "capoeira", "frevo", "maracatu", "baiao",
    "suspiro", "brigadeiro", "pudim", "pavlova", "trufa",
]


async def gerar_codigo_gestao(db: AsyncSession) -> str:
    """Gera um código de gestão único (palavra aleatória).

    Verifica unicidade apenas entre registros ativos. Se todas as palavras
    base estiverem ocupadas, adiciona sufixo numérico (ex: 'nuvem42').
    """
    from ..models import AnimalAdocao

    palavras = PALAVRAS.copy()
    random.shuffle(palavras)

    for palavra in palavras:
        exists = (await db.execute(
            select(AnimalAdocao.id).where(
                func.lower(AnimalAdocao.codigo_gestao) == palavra,
                AnimalAdocao.ativo == True,  # noqa: E712
            )
        )).scalar()
        if not exists:
            return palavra

    # Fallback: sufixo numérico
    while True:
        codigo = random.choice(PALAVRAS) + str(random.randint(10, 99))
        exists = (await db.execute(
            select(AnimalAdocao.id).where(
                func.lower(AnimalAdocao.codigo_gestao) == codigo,
                AnimalAdocao.ativo == True,  # noqa: E712
            )
        )).scalar()
        if not exists:
            return codigo
