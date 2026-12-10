"""
Testes de integração: /routing/* protegido pela flag AUTH_ENFORCED (P-503, P-504).
"""
import logging
import time

import pytest
from fastapi.testclient import TestClient

from app.core.auth_dependencies import get_jwt_validator
from app.core.config import settings
from app.main import app
from tests.hub_auth_helpers import (
    CHAVE_PRIVADA,
    CHAVE_PRIVADA_INTRUSA,
    CHAVE_SERVICO,
    ISSUER,
    ROTA_PROTEGIDA,
    _token,
    _token_hs256_com_chave_publica,
    _token_sem_assinatura,
    _validador,
)


# --------------------------------------------------------------------------- #
# Fixtures
# --------------------------------------------------------------------------- #
@pytest.fixture
def auth_ligada(monkeypatch):
    monkeypatch.setattr(settings, "AUTH_ENFORCED", True)
    monkeypatch.setattr(settings, "AUTH_ISSUER", ISSUER)
    monkeypatch.setattr(settings, "AUTH_COOKIE_NAME", "fh_access")
    monkeypatch.setattr(settings, "SERVICE_API_KEYS", f"outra-chave,{CHAVE_SERVICO}")
    validador = _validador()
    app.dependency_overrides[get_jwt_validator] = lambda: validador
    yield
    app.dependency_overrides.pop(get_jwt_validator, None)


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def _bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


# --------------------------------------------------------------------------- #
# P-503 / P-504: /routing/* protegido quando AUTH_ENFORCED=true
# --------------------------------------------------------------------------- #
class TestRoutingComAuthLigada:
    @pytest.mark.parametrize("role", ["ADMIN", "SELLER"])
    def test_admin_e_seller_acessam_via_bearer(self, auth_ligada, client, role):
        resposta = client.get(ROTA_PROTEGIDA, headers=_bearer(_token(role=role, cod_vendedor="V1")))
        assert resposta.status_code == 200

    def test_admin_acessa_via_cookie_fh_access(self, auth_ligada, client):
        client.cookies.set("fh_access", _token(role="ADMIN"))
        assert client.get(ROTA_PROTEGIDA).status_code == 200

    def test_user_recebe_403(self, auth_ligada, client):
        resposta = client.get(ROTA_PROTEGIDA, headers=_bearer(_token(role="USER")))
        assert resposta.status_code == 403

    def test_sem_credencial_recebe_401(self, auth_ligada, client):
        resposta = client.get(ROTA_PROTEGIDA)
        assert resposta.status_code == 401
        assert resposta.headers.get("WWW-Authenticate") == "Bearer"

    @pytest.mark.parametrize(
        "token",
        [
            pytest.param(lambda: _token(chave_privada=CHAVE_PRIVADA_INTRUSA), id="assinatura-forjada"),
            pytest.param(_token_sem_assinatura, id="alg-none"),
            pytest.param(_token_hs256_com_chave_publica, id="alg-hs256"),
            pytest.param(lambda: _token(exp=int(time.time()) - 120), id="expirado"),
            pytest.param(lambda: _token(iss="https://api-qa.fitoherb.test"), id="token-de-qa"),
            pytest.param(lambda: _token(aud="outro-sistema"), id="aud-errada"),
        ],
    )
    def test_token_invalido_recebe_401(self, auth_ligada, client, token):
        assert client.get(ROTA_PROTEGIDA, headers=_bearer(token())).status_code == 401

    def test_post_tambem_e_protegido(self, auth_ligada, client):
        assert client.post("/api/v1/routing/optimize", json={}).status_code == 401

    def test_x_api_key_valida_recebe_200(self, auth_ligada, client):
        resposta = client.get(ROTA_PROTEGIDA, headers={"X-API-Key": CHAVE_SERVICO})
        assert resposta.status_code == 200

    def test_x_api_key_invalida_recebe_401_mesmo_com_token_valido(self, auth_ligada, client):
        headers = {"X-API-Key": "chave-errada", **_bearer(_token(role="ADMIN"))}
        assert client.get(ROTA_PROTEGIDA, headers=headers).status_code == 401

    def test_nao_loga_token_nem_chave(self, auth_ligada, client, caplog):
        token = _token(chave_privada=CHAVE_PRIVADA_INTRUSA)
        with caplog.at_level(logging.DEBUG):
            client.get(ROTA_PROTEGIDA, headers=_bearer(token))
            client.get(ROTA_PROTEGIDA, headers={"X-API-Key": "chave-errada-secreta"})
        assert token not in caplog.text
        assert "chave-errada-secreta" not in caplog.text
        assert CHAVE_SERVICO not in caplog.text


class TestRotasPublicasInalteradas:
    def test_health_continua_publico(self, auth_ligada, client):
        assert client.get("/health").status_code == 200
        assert client.get("/api/v1/health").status_code == 200

    def test_chat_continua_sem_login(self, auth_ligada, client):
        assert client.get("/api/v1/chat/health").status_code not in (401, 403)


# --------------------------------------------------------------------------- #
# P-503: flag desligada preserva o comportamento atual
# --------------------------------------------------------------------------- #
class TestFlagDesligada:
    def test_padrao_e_desligado(self, monkeypatch):
        from app.core.config import Settings

        monkeypatch.delenv("AUTH_ENFORCED", raising=False)
        padrao = Settings(_env_file=None)
        assert padrao.AUTH_ENFORCED is False
        assert padrao.AUTH_COOKIE_NAME == "fh_access"
        assert padrao.AUTH_AUDIENCE == "fitoherb"

    def test_sem_credencial_continua_200(self, monkeypatch, client):
        monkeypatch.setattr(settings, "AUTH_ENFORCED", False)
        assert client.get(ROTA_PROTEGIDA).status_code == 200

    def test_token_lixo_e_ignorado_com_flag_desligada(self, monkeypatch, client):
        monkeypatch.setattr(settings, "AUTH_ENFORCED", False)
        assert client.get(ROTA_PROTEGIDA, headers=_bearer("lixo")).status_code == 200


class TestEntradasHostisHttp:
    def test_header_muito_aninhado_responde_401_e_nao_500(self, auth_ligada):
        from tests.hub_auth_helpers import _b64

        cabecalho = _b64(("[" * 100_000 + "]" * 100_000).encode())
        with TestClient(app, raise_server_exceptions=False) as c:
            resposta = c.get(ROTA_PROTEGIDA, headers=_bearer(f"{cabecalho}.e30.x"))
        assert resposta.status_code == 401

    def test_token_gigante_responde_401(self, auth_ligada, client):
        assert client.get(ROTA_PROTEGIDA, headers=_bearer("A" * 9000)).status_code == 401


class TestJwksIndisponivel:
    def test_s02_sem_jwks_utilizavel_responde_503(self, auth_ligada, client):
        from app.core.auth import JwksCache, JwtValidator

        def fetcher_fora_do_ar():
            raise ConnectionError("jwks fora do ar")

        validador = JwtValidator(JwksCache(fetcher=fetcher_fora_do_ar), issuer=ISSUER, audience="fitoherb")
        app.dependency_overrides[get_jwt_validator] = lambda: validador
        resposta = client.get(ROTA_PROTEGIDA, headers=_bearer(_token()))
        assert resposta.status_code == 503


class TestCsrfCookie:
    """S-06 / contrato §5: método não seguro autenticado por cookie exige X-Requested-With."""

    ROTA_POST = "/api/v1/routing/optimize"

    def test_post_com_cookie_sem_x_requested_with_recebe_403(self, auth_ligada, client):
        client.cookies.set("fh_access", _token(role="ADMIN"))
        resposta = client.post(self.ROTA_POST, json={})
        assert resposta.status_code == 403

    def test_post_com_cookie_e_x_requested_with_passa_pela_auth(self, auth_ligada, client):
        client.cookies.set("fh_access", _token(role="ADMIN"))
        resposta = client.post(self.ROTA_POST, json={}, headers={"X-Requested-With": "XMLHttpRequest"})
        assert resposta.status_code not in (401, 403)

    def test_x_requested_with_com_valor_errado_recebe_403(self, auth_ligada, client):
        client.cookies.set("fh_access", _token(role="ADMIN"))
        resposta = client.post(self.ROTA_POST, json={}, headers={"X-Requested-With": "fetch"})
        assert resposta.status_code == 403

    def test_post_com_bearer_e_isento(self, auth_ligada, client):
        resposta = client.post(self.ROTA_POST, json={}, headers=_bearer(_token(role="ADMIN")))
        assert resposta.status_code not in (401, 403)

    def test_post_com_x_api_key_e_isento(self, auth_ligada, client):
        resposta = client.post(self.ROTA_POST, json={}, headers={"X-API-Key": CHAVE_SERVICO})
        assert resposta.status_code not in (401, 403)

    def test_get_com_cookie_continua_sem_exigir_header(self, auth_ligada, client):
        client.cookies.set("fh_access", _token(role="ADMIN"))
        assert client.get(ROTA_PROTEGIDA).status_code == 200

    def test_post_com_cookie_invalido_continua_401(self, auth_ligada, client):
        client.cookies.set("fh_access", "lixo")
        assert client.post(self.ROTA_POST, json={}).status_code == 401
