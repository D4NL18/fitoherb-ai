"""
Utilitários compartilhados pelos testes da autenticação do Hub (P-500 a P-505).

Tokens assinados por pares RSA gerados no teste; JWKS servido em memória (sem rede).
"""
import base64
import hashlib
import hmac
import json
import time

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from app.core.auth import JwksCache, JwtValidator

ISSUER = "https://api.fitoherb.test"
KID = "chave-teste-1"
ROTA_PROTEGIDA = "/api/v1/routing/search-address?q="
CHAVE_SERVICO = "chave-servico-backend-teste"


# --------------------------------------------------------------------------- #
# Infraestrutura de chaves e tokens
# --------------------------------------------------------------------------- #
def _gerar_par_rsa():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


CHAVE_PRIVADA = _gerar_par_rsa()
CHAVE_PRIVADA_INTRUSA = _gerar_par_rsa()


def _jwk_publico(chave_privada, kid: str) -> dict:
    jwk = jwt.algorithms.RSAAlgorithm.to_jwk(chave_privada.public_key(), as_dict=True)
    jwk.update({"kid": kid, "use": "sig", "alg": "RS256"})
    return jwk


def _claims(**sobrescritas) -> dict:
    agora = int(time.time())
    claims = {
        "iss": ISSUER,
        "aud": "fitoherb",
        "sub": "pessoa@fitoherb.com.br",
        "name": "Pessoa Teste",
        "role": "ADMIN",
        "iat": agora,
        "exp": agora + 900,
    }
    claims.update(sobrescritas)
    return {k: v for k, v in claims.items() if v is not None}


def _token(chave_privada=CHAVE_PRIVADA, kid: str = KID, **claims) -> str:
    return jwt.encode(_claims(**claims), chave_privada, algorithm="RS256", headers={"kid": kid})


def _b64(dados: bytes) -> str:
    return base64.urlsafe_b64encode(dados).rstrip(b"=").decode()


def _token_sem_assinatura() -> str:
    cabecalho = _b64(json.dumps({"alg": "none", "typ": "JWT", "kid": KID}).encode())
    corpo = _b64(json.dumps(_claims()).encode())
    return f"{cabecalho}.{corpo}."


def _token_hs256_com_chave_publica() -> str:
    """Ataque de confusão de algoritmo: HS256 usando a chave pública como segredo."""
    pem_publico = CHAVE_PRIVADA.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    cabecalho = _b64(json.dumps({"alg": "HS256", "typ": "JWT", "kid": KID}).encode())
    corpo = _b64(json.dumps(_claims()).encode())
    assinatura = hmac.new(pem_publico, f"{cabecalho}.{corpo}".encode(), hashlib.sha256).digest()
    return f"{cabecalho}.{corpo}.{_b64(assinatura)}"


class FetcherFalso:
    """Simula o GET do JWKS contando as chamadas."""

    def __init__(self, *jwks_por_chamada: dict):
        self.respostas = list(jwks_por_chamada)
        self.chamadas = 0

    def __call__(self) -> dict:
        indice = min(self.chamadas, len(self.respostas) - 1)
        self.chamadas += 1
        return self.respostas[indice]


class RelogioFalso:
    def __init__(self, inicio: float = 1_000.0):
        self.agora = inicio

    def __call__(self) -> float:
        return self.agora


def _validador(fetcher=None) -> JwtValidator:
    fetcher = fetcher or FetcherFalso({"keys": [_jwk_publico(CHAVE_PRIVADA, KID)]})
    return JwtValidator(jwks_cache=JwksCache(fetcher=fetcher), issuer=ISSUER, audience="fitoherb")
