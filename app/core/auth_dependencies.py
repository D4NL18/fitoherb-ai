"""
Dependências FastAPI da autenticação do Hub Fitoherb (P-503, P-504, ADR-006).

- `obter_usuario_autenticado`: exige token válido (cookie `AUTH_COOKIE_NAME` ou Bearer);
  com cookie, métodos não seguros exigem `X-Requested-With: XMLHttpRequest` (S-06).
- `exigir_acesso_roteirizacao`: protege `/routing/*` (ADMIN, SELLER ou `X-API-Key`)
  somente quando `AUTH_ENFORCED=true`; com a flag desligada, nada muda.
"""
from __future__ import annotations

import logging
import threading
from typing import Optional, Tuple, Union

from fastapi import Depends, HTTPException, Request, status

from app.core.auth import (
    JwksCache,
    JwksIndisponivelError,
    JwtValidator,
    TokenInvalidoError,
    UsuarioAutenticado,
    api_key_valida,
    fetcher_http,
)
from app.core.config import settings

logger = logging.getLogger(__name__)

CARGOS_ROTEIRIZACAO = frozenset({"ADMIN", "SELLER"})
CREDENCIAL_SERVICO = "SERVICO"
METODOS_SEGUROS = frozenset({"GET", "HEAD", "OPTIONS"})

_ERRO_401 = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="Sessão ausente ou expirada. Faça login novamente.",
    headers={"WWW-Authenticate": "Bearer"},
)
_ERRO_403 = HTTPException(
    status_code=status.HTTP_403_FORBIDDEN,
    detail="Seu cargo não tem acesso a este serviço.",
)
_ERRO_403_CSRF = HTTPException(
    status_code=status.HTTP_403_FORBIDDEN,
    detail="Requisição recusada: cabeçalho X-Requested-With ausente.",
)
_ERRO_503 = HTTPException(
    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
    detail="Serviço de autenticação indisponível. Tente novamente em instantes.",
)

_validador_lock = threading.Lock()
_validador: Optional[Tuple[Tuple[str, str, str, int], JwtValidator]] = None


def get_jwt_validator() -> JwtValidator:
    """Validador único por configuração (o cache do JWKS sobrevive entre requisições)."""
    global _validador
    chave = (settings.AUTH_JWKS_URL, settings.AUTH_ISSUER, settings.AUTH_AUDIENCE, settings.AUTH_JWKS_CACHE_SECONDS)
    with _validador_lock:
        if _validador is None or _validador[0] != chave:
            cache = JwksCache(fetcher=fetcher_http(settings.AUTH_JWKS_URL), ttl_segundos=settings.AUTH_JWKS_CACHE_SECONDS)
            _validador = (chave, JwtValidator(cache, issuer=settings.AUTH_ISSUER, audience=settings.AUTH_AUDIENCE))
        return _validador[1]


def _extrair_token(request: Request) -> Tuple[Optional[str], bool]:
    """Retorna (token, veio_do_cookie). Bearer tem precedência sobre o cookie."""
    autorizacao = request.headers.get("Authorization", "")
    esquema, _, credencial = autorizacao.partition(" ")
    if esquema.lower() == "bearer" and credencial.strip():
        return credencial.strip(), False
    return request.cookies.get(settings.AUTH_COOKIE_NAME) or None, True


def _csrf_valido(request: Request) -> bool:
    """S-06 / contrato §5: método não seguro com sessão por cookie exige X-Requested-With."""
    if request.method in METODOS_SEGUROS:
        return True
    return request.headers.get("X-Requested-With") == "XMLHttpRequest"


def obter_usuario_autenticado(
    request: Request,
    validador: JwtValidator = Depends(get_jwt_validator),
) -> UsuarioAutenticado:
    token, veio_do_cookie = _extrair_token(request)
    if not token:
        raise _ERRO_401
    try:
        usuario = validador.validar(token)
    except TokenInvalidoError as exc:
        logger.info("Token rejeitado: %s.", exc)
        raise _ERRO_401 from None
    except JwksIndisponivelError:
        logger.error("JWKS indisponível; não foi possível validar o token.")
        raise _ERRO_503 from None
    if veio_do_cookie and not _csrf_valido(request):
        logger.info("Requisição com cookie sem X-Requested-With em %s.", request.url.path)
        raise _ERRO_403_CSRF
    return usuario


def exigir_acesso_roteirizacao(
    request: Request,
    validador: JwtValidator = Depends(get_jwt_validator),
) -> Union[UsuarioAutenticado, str, None]:
    if not settings.AUTH_ENFORCED:
        return None

    api_key = request.headers.get("X-API-Key")
    if api_key is not None:
        if api_key_valida(api_key, settings.SERVICE_API_KEYS):
            return CREDENCIAL_SERVICO
        logger.info("X-API-Key rejeitada em %s.", request.url.path)
        raise _ERRO_401

    usuario = obter_usuario_autenticado(request, validador)
    if usuario.role not in CARGOS_ROTEIRIZACAO:
        raise _ERRO_403
    return usuario
