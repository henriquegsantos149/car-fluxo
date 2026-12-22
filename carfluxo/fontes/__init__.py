"""Fontes públicas consultadas pelo CAR Fluxo.

Cada consulta devolve, além dos dados, um RegistroFonte: o que foi consultado,
quando, em que escala e se respondeu. A regra do sistema é: fonte que não
respondeu vira pendência para o analista ("não avaliado"), nunca "sem achado".
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field


@dataclass
class RegistroFonte:
    id: str
    titulo: str
    orgao: str
    url: str
    status: str = "ok"  # ok | indisponivel | sem_cobertura | nao_consultada
    consultado_em: str | None = None
    escala: str | None = None
    observacao: str | None = None
    feicoes: int | None = None
    extra: dict = field(default_factory=dict)

    def dict(self) -> dict:
        return asdict(self)
