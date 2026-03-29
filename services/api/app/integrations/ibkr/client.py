from __future__ import annotations
# app/integrations/ibkr/client.py
from dataclasses import dataclass

from ib_insync import IB
from ...core.config import settings


@dataclass
class IBKRConfig:
    host: str = settings.IBKR_HOST
    port: int = settings.IBKR_PORT
    client_id: int = settings.IBKR_CLIENT_ID


def connect_ibkr(cfg: IBKRConfig | None = None) -> IB:
    """
    NOTE:
    - On Fly.io, this will NOT reach your local TWS/Gateway unless you set up a tunnel/VPN.
    - We keep this as a helper, but callers should gate with settings.IBKR_ENABLED.
    """
    cfg = cfg or IBKRConfig()
    ib = IB()
    ib.connect(cfg.host, cfg.port, clientId=cfg.client_id, timeout=10)
    return ib
