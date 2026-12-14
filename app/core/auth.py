"""
Validação da sessão do Hub Fitoherb (contrato `auth-hub.md`, ADR-006).

- P-500: JWT RS256 validado pela chave pública do JWKS do backend-v2
  (`iss`, `aud`, `exp`, `iat`, `sub` obrigatórios; algoritmo fixo RS256).
- P-501: JWKS em cache por 5 min; `kid` desconhecido força um novo fetch,
  limitado a um por intervalo para não martelar o backend.
- P-502: credencial de serviço `X-API-Key` comparada em tempo constante.

Este módulo não conhece FastAPI; as dependências HTTP ficam em
`app.core.auth_dependencies`. Nunca loga tokens nem chaves.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import threading
import time
from typing import Any, Callable, Dict, Literal, Optional

import httpx
import jwt
from jwt.algorithms import RSAAlgorithm
from pydantic import BaseModel, ConfigDict

logger = logging.getLogger(__name__)

ALGORITMO = "RS256"
TAMANHO_MAXIMO_TOKEN = 8 * 1024  # S-01: tokens legítimos têm < 2 KB
# Erros que o PyJWT pode deixar escapar com entrada hostil (S-01, GHSA-8wjv-2p76-3863).
_ERROS_DE_PARSE = (jwt.PyJWTError, ValueError, TypeError, RecursionError)
CARGOS = ("ADMIN", "USER", "SELLER")
Cargo = Literal["ADMIN", "USER", "SELLER"]

FetcherJwks = Callable[[], Dict[str, Any]]
Relogio = Callable[[], float]


class UsuarioAutenticado(BaseModel):
    """Identidade extraída de um token válido. `cod_vendedor` só existe para SELLER."""

    model_config = ConfigDict(frozen=True)

    email: str
    role: Cargo
    cod_vendedor: Optional[str] = None


class TokenInvalidoError(Exception):
    """Token ausente, malformado, com assinatura/claims inválidas ou chave desconhecida."""


class JwksIndisponivelError(Exception):
    """JWKS nunca pôde ser carregado (sem chaves em cache)."""


def fetcher_http(url: str, timeout_segundos: float = 5.0) -> FetcherJwks:
    """Cria um fetcher que busca o JWKS por HTTP GET."""

    def _buscar() -> Dict[str, Any]:
        resposta = httpx.get(url, timeout=timeout_segundos)
        resposta.raise_for_status()
        return resposta.json()

    return _buscar


class JwksCache:
    """Cache em memória das chaves públicas RS256 indexadas por `kid`."""

    def __init__(
        self,
        fetcher: FetcherJwks,
        ttl_segundos: int = 300,
        intervalo_minimo_refetch: float = 30.0,
        idade_maxima_segundos: int = 24 * 3600,
        relogio: Relogio = time.monotonic,
    ) -> None:
        self._fetcher = fetcher
        self._ttl = ttl_segundos
        self._idade_maxima = idade_maxima_segundos
        self._intervalo_minimo = intervalo_minimo_refetch
        self._relogio = relogio
        self._chaves: Dict[str, Any] = {}
        self._carregado_em: Optional[float] = None
        self._tentativa_em: Optional[float] = None
        self._forcado_em: Optional[float] = None
        self._lock = threading.Lock()

    def chave(self, kid: str) -> Optional[Any]:
        """Retorna a chave pública do `kid`, ou None se ela não existir no JWKS."""
        with self._lock:
            if self._precisa_carregar() and self._passou_intervalo(self._tentativa_em):
                self._recarregar()
            elif kid not in self._chaves and self._passou_intervalo(self._forcado_em):
                # Rotação de chave: um único refetch, limitado por intervalo (anti-DoS com kids aleatórios).
                self._forcado_em = self._relogio()
                self._recarregar()
            if self._carregado_em is not None and self._relogio() - self._carregado_em >= self._idade_maxima:
                # S-02: sem atualizar há mais de 24 h, as chaves antigas deixam de valer (fail-closed).
                self._chaves = {}
                self._carregado_em = None
            if self._carregado_em is None:
                raise JwksIndisponivelError()
            return self._chaves.get(kid)

    def _precisa_carregar(self) -> bool:
        return self._carregado_em is None or self._relogio() - self._carregado_em >= self._ttl

    def _passou_intervalo(self, instante: Optional[float]) -> bool:
        return instante is None or self._relogio() - instante >= self._intervalo_minimo

    def _recarregar(self) -> None:
        self._tentativa_em = self._relogio()
        try:
            jwks = self._fetcher()
            self._chaves = _extrair_chaves_rs256(jwks)
            self._carregado_em = self._relogio()
        except Exception as exc:  # rede, HTTP ou JSON inválido
            # Mantém as chaves anteriores (se houver) até o próximo ciclo.
            logger.warning("Falha ao atualizar o JWKS (%s); mantendo chaves em cache.", type(exc).__name__)


def _extrair_chaves_rs256(jwks: Dict[str, Any]) -> Dict[str, Any]:
    chaves: Dict[str, Any] = {}
    for jwk in jwks.get("keys", []):
        if jwk.get("kty") != "RSA" or not jwk.get("kid"):
            continue
        if jwk.get("alg", ALGORITMO) != ALGORITMO or jwk.get("use", "sig") != "sig":
            continue
        try:
            chaves[jwk["kid"]] = RSAAlgorithm.from_jwk(jwk)
        except Exception as exc:  # S-03: um JWK ruim não derruba o set inteiro
            logger.warning(
                "JWK ignorado (kid=%.64s): %s.", str(jwk["kid"]), type(exc).__name__
            )
    return chaves


class JwtValidator:
    """Valida o token de acesso do hub e devolve o `UsuarioAutenticado`."""

    def __init__(self, jwks_cache: JwksCache, issuer: str, audience: str, leeway_segundos: int = 30) -> None:
        self._jwks = jwks_cache
        self._issuer = issuer
        self._audience = audience
        self._leeway = leeway_segundos

    def validar(self, token: str) -> UsuarioAutenticado:
        if not self._issuer:
            raise TokenInvalidoError("issuer não configurado")
        if not isinstance(token, str) or len(token) > TAMANHO_MAXIMO_TOKEN:
            raise TokenInvalidoError("token ausente ou grande demais")
        try:
            cabecalho = jwt.get_unverified_header(token)
        except _ERROS_DE_PARSE as exc:
            raise TokenInvalidoError("token malformado") from exc

        if cabecalho.get("alg") != ALGORITMO:
            raise TokenInvalidoError("algoritmo não permitido")
        kid = cabecalho.get("kid")
        if not isinstance(kid, str) or not kid:
            raise TokenInvalidoError("kid ausente")

        chave = self._jwks.chave(kid)
        if chave is None:
            raise TokenInvalidoError("kid desconhecido")

        try:
            claims = jwt.decode(
                token,
                key=chave,
                algorithms=[ALGORITMO],
                audience=self._audience,
                issuer=self._issuer,
                leeway=self._leeway,
                options={"require": ["exp", "iat", "iss", "aud", "sub"]},
            )
        except _ERROS_DE_PARSE as exc:
            raise TokenInvalidoError("token inválido") from exc

        return _usuario_das_claims(claims)


def _usuario_das_claims(claims: Dict[str, Any]) -> UsuarioAutenticado:
    role = claims.get("role")
    email = claims.get("sub")
    if role not in CARGOS or not isinstance(email, str) or not email:
        raise TokenInvalidoError("claims obrigatórias inválidas")
    cod_vendedor = claims.get("cod_vendedor") if role == "SELLER" else None
    if cod_vendedor is not None and not isinstance(cod_vendedor, str):
        raise TokenInvalidoError("cod_vendedor inválido")
    return UsuarioAutenticado(email=email, role=role, cod_vendedor=cod_vendedor)


def _digest(valor: str) -> bytes:
    return hashlib.sha256(valor.encode("utf-8")).digest()


def api_key_valida(informada: Optional[str], configuradas: str) -> bool:
    """
    P-502: compara a chave informada com cada chave configurada em tempo constante.
    Compara digests SHA-256 (tamanho fixo) e percorre a lista inteira sem atalho.
    """
    if not informada:
        return False
    chaves = [c.strip() for c in configuradas.split(",") if c.strip()]
    digest_informado = _digest(informada)
    valida = False
    for chave in chaves:
        valida |= hmac.compare_digest(digest_informado, _digest(chave))
    return valida
