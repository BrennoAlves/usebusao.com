"""
Gerenciador de atualizações de dados.

Coordena o fluxo de scraping → diff → atualização do banco,
garantindo que mudanças sejam registradas e logs mantidos.
"""
import logging
from datetime import datetime, time, timezone
from sqlalchemy import select, delete
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models import Empresa, Rota, Horario, SyncLog, LogLevel
from app.services.slug_service import resolve_unique_route_slug

logger = logging.getLogger(__name__)

class RouteUpdateService:
    """
    Service para atualizar rotas com validações de segurança.
    
    Este service implementa validações para evitar sobrescrever dados bons
    com dados ruins (ex: parsing com falha).
    
    Validações implementadas:
    - Rejeitar rotas sem horários (possível falha de parsing)
    - Rejeitar quedas bruscas de horários (>50% de perda)
    
    Attributes:
        db: Sessão assíncrona do banco de dados
        empresa: Empresa cujas rotas estão sendo atualizadas
    """
    
    def __init__(self, db: AsyncSession, empresa: Empresa):
        self.db = db
        self.empresa = empresa

    async def log(self, level: LogLevel, message: str, route_number: str | None = None, details: str | None = None):
        """
        Salva um log de sincronização no banco de dados.
        
        Args:
            level: Nível do log (INFO, WARNING, ERROR)
            message: Mensagem principal do log
            route_number: Número da rota relacionada (opcional)
            details: Detalhes adicionais (opcional)
            
        Note:
            Logs são também exibidos no console para debug em tempo real.
        """
        log_entry = SyncLog(
            level=level,
            route_number=route_number,
            message=message,
            details=details,
            created_at=datetime.now(timezone.utc)
        )
        self.db.add(log_entry)
        # Commit imediato para garantir que o log seja salvo mesmo se houver rollback depois? 
        # Idealmente sim, mas dentro de uma transação maior pode ser problema. 
        # Vamos deixar o commit para o caller ou flush.
        await self.db.flush()
        
        # Logar tambem no console
        if level == LogLevel.ERROR:
            logger.error(f"[{route_number}] {message}")
        elif level == LogLevel.WARNING:
            logger.warning(f"[{route_number}] {message}")
        else:
            logger.info(f"[{route_number}] {message}")

    async def update_route(self, route_data: dict, schedules_data: list[dict]) -> bool:
        """
        Tenta atualizar uma rota com validações de segurança.
        
        Args:
            route_data: Dicionário com dados da rota (numero, nome, origem, destino, etc.)
            schedules_data: Lista de horários da rota
            
        Returns:
            True se rota foi atualizada/criada com sucesso
            False se atualização foi rejeitada por validação de segurança
            
        Validações:
            1. Rejeita rotas sem horários (possível erro de parsing)
            2. Rejeita quedas >50% de horários (possível erro de extração)
            
        Examples:
            >>> service = RouteUpdateService(db, empresa)
            >>> success = await service.update_route(
            ...     {"numero": "101", "nome": "Centro-Praia"},
            ...     [{"dia_semana": 0, "hora": "08:00"}]
            ... )
        """
        numero = route_data.get("numero")
        if not numero:
            await self.log(LogLevel.ERROR, "Dados de rota sem número identificador.")
            return False

        # Validação de Segurança 1: Rota sem horários (potencial erro de parsing)
        if not schedules_data:
            await self.log(
                LogLevel.ERROR, 
                f"Atualização rejeitada: Rota {numero} não tem horários coletados.", 
                route_number=numero,
                details="O scraper retornou 0 horários. Isso indica falha no PDF ou mudança de layout."
            )
            return False

        # Buscar rota existente
        query = select(Rota).where(
            Rota.empresa_id == self.empresa.id,
            Rota.numero == str(numero)
        ).options(selectinload(Rota.horarios))
        
        result = await self.db.execute(query)
        existing_route = result.scalar_one_or_none()

        if existing_route:
            # Validação de Segurança 2: Mudança drástica (ex: perdeu 80% dos horários)
            old_count = len(existing_route.horarios)
            new_count = len(schedules_data)
            
            if old_count > 0 and new_count < (old_count * 0.5):
                # Se cair pela metade, alerta CRÍTICO mas talvez ainda permita se for intencional?
                # Regra do usuário: "se algo for incosistente não atualizar aquela rota"
                # Vou ser conservador: Bloquear atualização drástica negativa.
                await self.log(
                    LogLevel.ERROR,
                    f"Atualização suspeita rejeitada: Queda brusca de horários ({old_count} -> {new_count}).",
                    route_number=numero,
                    details=f"Segurança ativada. Verifique manualamente o PDF."
                )
                return False
            
            # Atualizar rota existente
            existing_route.nome = route_data.get("nome", existing_route.nome)
            existing_route.slug = await resolve_unique_route_slug(
                db=self.db,
                numero=existing_route.numero,
                nome=existing_route.nome,
                empresa_slug=self.empresa.slug,
                exclude_rota_id=existing_route.id,
            )
            existing_route.origem = route_data.get("origem", existing_route.origem)
            existing_route.destino = route_data.get("destino", existing_route.destino)
            existing_route.tipo = route_data.get("tipo", existing_route.tipo)
            existing_route.descricao = route_data.get("descricao", existing_route.descricao)
            if route_data.get("observacoes"):
                existing_route.observacoes = route_data["observacoes"]
            
            # Substituir horários (delete all + insert new)
            # Como já passou na validação, podemos assumir que os novos estão OK.
            
            # Remover horários antigos
            await self.db.execute(delete(Horario).where(Horario.rota_id == existing_route.id))
            
            # Inserir novos
            self._insert_schedules(existing_route.id, schedules_data)
            
            await self.log(LogLevel.INFO, f"Rota {numero} atualizada com sucesso ({new_count} horários).", route_number=numero)
            return True

        else:
            # Criar nova rota
            nome_rota = route_data.get("nome", f"Linha {numero}")
            slug = await resolve_unique_route_slug(
                db=self.db,
                numero=str(numero),
                nome=nome_rota,
                empresa_slug=self.empresa.slug,
            )
            new_route = Rota(
                empresa_id=self.empresa.id,
                numero=str(numero),
                nome=nome_rota,
                slug=slug,
                origem=route_data.get("origem"),
                destino=route_data.get("destino"),
                tipo=route_data.get("tipo", "urbano"),
                descricao=route_data.get("descricao"),
                observacoes=route_data.get("observacoes"),
                ativa=True,
            )
            self.db.add(new_route)
            await self.db.flush() # Para ter ID
            
            self._insert_schedules(new_route.id, schedules_data)
            
            await self.log(LogLevel.INFO, f"Nova rota {numero} criada com sucesso ({len(schedules_data)} horários).", route_number=numero)
            return True

    def _insert_schedules(self, rota_id: int, schedules_data: list[dict]):
        """
        Insere horários no banco de dados para uma rota.
        
        Args:
            rota_id: ID da rota no banco
            schedules_data: Lista de dicionários com horários
                Formato esperado: {"hora": "HH:MM", "dia_semana": int, "observacao": str}
                
        Note:
            Horários com formato inválido são silenciosamente ignorados.
        """
        for h in schedules_data:
            hora_str = h.get("hora", "00:00")
            try:
                hora_parts = hora_str.split(":")
                hora_obj = time(int(hora_parts[0]), int(hora_parts[1]))
            except:
                continue # Skip invalid time

            horario = Horario(
                rota_id=rota_id,
                dia_semana=h.get("dia_semana", 0),
                hora=hora_obj,
                observacao=h.get("observacao"),
                nota=h.get("nota"),
            )
            self.db.add(horario)
