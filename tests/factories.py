"""Factories de dados para testes (unit/integration)."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import date, datetime, time
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Acesso,
    Empresa,
    EventoEspecial,
    EventoRota,
    Horario,
    HorarioEspecial,
    LogExecucao,
    MudancaHorario,
    ProblemaRota,
    Recado,
    Rota,
)
from app.models.rota import gerar_slug_rota


class FakeScraper:
    """Scraper em memória — devolve um ScrapeResult pronto, sem rede nem browser.

    Implementa a interface `app.services.scraper_service.Scraper`. Passe `erro`
    para simular uma falha de scraping (o orquestrador registra LogExecucao).
    """

    def __init__(self, payload: dict[str, Any], *, erro: Exception | None = None):
        self.payload = payload
        self.erro = erro

    async def __aenter__(self) -> FakeScraper:
        return self

    async def __aexit__(self, exc_type, exc, tb) -> bool:
        return False

    async def scrape_all(self) -> dict[str, Any]:
        if self.erro:
            raise self.erro
        return self.payload

    def validate_rota(self, rota: dict[str, Any]) -> bool:
        return bool(rota.get("numero") and rota.get("nome"))

    def validate_horario(self, horario: dict[str, Any]) -> bool:
        return bool(horario.get("hora"))


def fake_processar_observacoes(
    retorno: str | None = None, *, erro: Exception | None = None
) -> Callable[[str], Awaitable[str | None]]:
    """Dublê do colaborador `processar_observacoes` (Gemini) do scraper_service.

    Sem argumentos, devolve o texto recebido — o mesmo fallback do Gemini real
    quando a IA está desligada.
    """

    async def _processar(texto: str) -> str | None:
        if erro:
            raise erro
        return texto if retorno is None else retorno

    return _processar


async def make_empresa(
    db: AsyncSession,
    *,
    nome: str = "Viação Teste",
    slug: str = "viacao-teste",
    site_url: str | None = "https://example.com",
    ativa: bool = True,
) -> Empresa:
    empresa = Empresa(nome=nome, slug=slug, site_url=site_url, ativa=ativa)
    db.add(empresa)
    await db.commit()
    await db.refresh(empresa)
    return empresa


async def make_rota(
    db: AsyncSession,
    *,
    empresa_id: int,
    numero: str = "101",
    nome: str = "Centro/Bairro",
    origem: str | None = "Centro",
    destino: str | None = "Bairro",
    ativa: bool = True,
    observacoes: str | None = None,
    slug: str | None = None,
) -> Rota:
    rota = Rota(
        empresa_id=empresa_id,
        numero=numero,
        nome=nome,
        slug=slug or gerar_slug_rota(numero, nome),
        origem=origem,
        destino=destino,
        ativa=ativa,
        observacoes=observacoes,
    )
    db.add(rota)
    await db.commit()
    await db.refresh(rota)
    return rota


async def make_horario(
    db: AsyncSession,
    *,
    rota_id: int,
    dia_semana: int = 0,
    hora: time = time(8, 0),
    observacao: str | None = None,
    nota: str | None = None,
) -> Horario:
    horario = Horario(
        rota_id=rota_id,
        dia_semana=dia_semana,
        hora=hora,
        observacao=observacao,
        nota=nota,
    )
    db.add(horario)
    await db.commit()
    await db.refresh(horario)
    return horario


async def make_evento(
    db: AsyncSession,
    *,
    nome: str = "Evento Teste",
    tema: str = "carnaval",
    data_inicio: date,
    data_fim: date,
    descricao: str | None = None,
    ativo: bool = True,
) -> EventoEspecial:
    evento = EventoEspecial(
        nome=nome,
        tema=tema,
        data_inicio=data_inicio,
        data_fim=data_fim,
        descricao=descricao,
        ativo=ativo,
    )
    db.add(evento)
    await db.commit()
    await db.refresh(evento)
    return evento


async def make_evento_rota(
    db: AsyncSession,
    *,
    evento_id: int,
    rota_id: int,
) -> EventoRota:
    assoc = EventoRota(evento_id=evento_id, rota_id=rota_id)
    db.add(assoc)
    await db.commit()
    await db.refresh(assoc)
    return assoc


async def make_horario_especial(
    db: AsyncSession,
    *,
    evento_id: int,
    rota_id: int,
    dia_semana: int = 0,
    hora: time = time(9, 0),
    observacao: str | None = None,
    nota: str | None = None,
) -> HorarioEspecial:
    horario = HorarioEspecial(
        evento_id=evento_id,
        rota_id=rota_id,
        dia_semana=dia_semana,
        hora=hora,
        observacao=observacao,
        nota=nota,
    )
    db.add(horario)
    await db.commit()
    await db.refresh(horario)
    return horario


async def make_recado(
    db: AsyncSession,
    *,
    nome: str = "Usuário Teste",
    mensagem: str = "Mensagem teste",
    email: str | None = "teste@example.com",
    lido: bool = False,
    arquivado: bool = False,
    created_at: datetime | None = None,
) -> Recado:
    recado = Recado(
        nome=nome,
        email=email,
        mensagem=mensagem,
        lido=lido,
        arquivado=arquivado,
        created_at=created_at or datetime.utcnow(),
    )
    db.add(recado)
    await db.commit()
    await db.refresh(recado)
    return recado


async def make_problema(
    db: AsyncSession,
    *,
    rota_id: int,
    texto: str = "Horário divergente",
    resolvido: bool = False,
) -> ProblemaRota:
    problema = ProblemaRota(rota_id=rota_id, texto=texto, resolvido=resolvido)
    db.add(problema)
    await db.commit()
    await db.refresh(problema)
    return problema


async def make_log_execucao(
    db: AsyncSession,
    *,
    empresa_id: int | None = None,
    status: str = "success",
    operacao: str = "scraping",
    detalhes: str = "Execução de teste",
    rotas_atualizadas: int | None = None,
    horarios_atualizados: int | None = None,
    timestamp: datetime | None = None,
) -> LogExecucao:
    log = LogExecucao(
        empresa_id=empresa_id,
        status=status,
        operacao=operacao,
        detalhes=detalhes,
        rotas_atualizadas=rotas_atualizadas,
        horarios_atualizados=horarios_atualizados,
    )
    if timestamp is not None:
        log.timestamp = timestamp
    db.add(log)
    await db.commit()
    await db.refresh(log)
    return log


async def make_mudanca_horario(
    db: AsyncSession,
    *,
    rota_id: int,
    tipo: str = MudancaHorario.TIPO_ADICAO,
    detalhes: str | None = "Mudança teste",
    dia_semana: int | None = 0,
    hora_anterior: str | None = None,
    hora_nova: str | None = "08:00",
    data: datetime | None = None,
    sentidos: str | None = None,
) -> MudancaHorario:
    mudanca = MudancaHorario(
        rota_id=rota_id,
        tipo=tipo,
        detalhes=detalhes,
        dia_semana=dia_semana,
        hora_anterior=hora_anterior,
        hora_nova=hora_nova,
        sentidos=sentidos,
    )
    if data is not None:
        mudanca.data = data
    db.add(mudanca)
    await db.commit()
    await db.refresh(mudanca)
    return mudanca


async def make_acesso(
    db: AsyncSession,
    *,
    rota_id: int | None = None,
    origem: str | None = None,
    ip_hash: str | None = "iphash",
    user_agent: str | None = "pytest",
    timestamp: datetime | None = None,
) -> Acesso:
    acesso = Acesso(
        rota_id=rota_id,
        origem=origem,
        ip_hash=ip_hash,
        user_agent=user_agent,
        timestamp=timestamp or datetime.utcnow(),
    )
    db.add(acesso)
    await db.commit()
    await db.refresh(acesso)
    return acesso
