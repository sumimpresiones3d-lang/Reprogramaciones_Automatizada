"""
Utilidades para autenticación y sesión con eSUM via requests.
Reemplaza la lógica de Selenium para descargas directas.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Optional

import requests
from requests import Session, Timeout, RequestException

log = logging.getLogger("utils.esum_session")

# Password hasheada por defecto (72444207 -> SHA512)
_DEFAULT_HASHED_PASSWORD = (
    "7184400a6feb8bf564b8da76fe0992794ae65f0d5f12bc5c848176dbbe20a1e6"
    "110da3eae256673b912c81abea4e45ae1c9e70cacaeabfbc197ed6bb1fd617ca"
)


class ESumSessionError(RuntimeError):
    """Error durante la creación o uso de sesión eSUM"""
    pass


@dataclass(frozen=True)
class ESumSessionConfig:
    """Configuración para crear sesión autenticada con eSUM"""
    base_url: str = "https://esum.red.pe"
    user: str = "72444207"
    hashed_password: str = _DEFAULT_HASHED_PASSWORD
    user_agent: str = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
    verify_tls: bool = True
    request_timeout: int = 30

    @property
    def login_url(self) -> str:
        return f"{self.base_url}/includes/process_login.php"


def create_authenticated_session(cfg: ESumSessionConfig) -> Session:
    """
    Crea y autentica una sesión con eSUM obteniendo la cookie 'sec_session_id'.
    
    Args:
        cfg: Configuración de sesión
        
    Returns:
        Session autenticada con cookies válidas
        
    Raises:
        ESumSessionError: Si el login falla o no se obtiene la cookie
    """
    log.info(f"Creando sesión autenticada para usuario {cfg.user}")
    
    session = requests.Session()
    session.headers.update({
        "User-Agent": cfg.user_agent,
        "Accept": "text/csv, text/plain, application/vnd.ms-excel, */*",
    })
    session.verify = cfg.verify_tls
    
    # Realizar login
    _login(session, cfg)
    
    log.info("✓ Sesión autenticada exitosamente")
    return session


def _login(session: Session, cfg: ESumSessionConfig) -> None:

    if not cfg.user or not cfg.hashed_password:
        raise ESumSessionError("Credenciales no configuradas")

    payload = {
        "usuario_l": cfg.user,
        "p_l": cfg.hashed_password,
    }
    
    
    try:
        response = session.post(
            cfg.login_url, 
            data=payload, 
            timeout=cfg.request_timeout
        )
    except Timeout as exc:
        raise ESumSessionError("Timeout durante el login en eSUM") from exc
    except RequestException as exc:
        raise ESumSessionError(f"Error de red en login eSUM: {exc}") from exc

    body = (response.text or "").strip()
    
    if response.status_code != 200:
        raise ESumSessionError(
            f"Login HTTP {response.status_code}: {body[:200]}"
        )
    
    if body != "1":
        raise ESumSessionError(f"Login rechazado por eSUM: respuesta '{body}'")
    
    if "sec_session_id" not in session.cookies.keys():
        raise ESumSessionError(
            "Login sin cookie "
        )
    
    log.debug(f"Login exitoso, cookie obtenida: {session.cookies.get('sec_session_id')[:20]}")
