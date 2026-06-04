"""Schemas Pydantic para validação e serialização de horários."""

from datetime import datetime, time

from pydantic import BaseModel, ConfigDict, Field, field_validator


class HorarioBase(BaseModel):
    """Base schema for Horario."""

    dia_semana: int = Field(..., ge=0, le=6, description="Dia da semana (0=Segunda, 6=Domingo)")
    hora: str = Field(..., pattern=r"^\d{2}:\d{2}$", description="Hora no formato HH:MM")
    observacao: str | None = Field(None, max_length=255, description="Observação sobre o horário")
    nota: str | None = Field(
        None, max_length=100, description="Anotação adjacente ao horário no PDF"
    )

    @field_validator("hora")
    @classmethod
    def validate_hora(cls, v: str) -> str:
        """Validate that hora is a valid time."""
        try:
            parts = v.split(":")
            hour = int(parts[0])
            minute = int(parts[1])
            if not (0 <= hour <= 23 and 0 <= minute <= 59):
                raise ValueError("Invalid time")
        except (ValueError, IndexError):
            raise ValueError("Hora must be in format HH:MM (00:00-23:59)")
        return v


class HorarioCreate(HorarioBase):
    """Schema for creating a new Horario."""

    rota_id: int = Field(..., description="ID da rota")


class HorarioResponse(HorarioBase):
    """Schema for Horario response."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    rota_id: int
    created_at: datetime
    updated_at: datetime

    @field_validator("hora", mode="before")
    @classmethod
    def format_hora(cls, v):
        """Convert time object to string if needed."""
        if isinstance(v, time):
            return v.strftime("%H:%M")
        return v


class HorarioPorDia(BaseModel):
    """Schema for schedules grouped by day."""

    dia_semana: int
    dia_nome: str
    horarios: list[str]
