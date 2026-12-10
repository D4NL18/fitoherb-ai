"""
Testes unitários da validação de sessão do Hub (P-500 JWT RS256, P-501 cache JWKS, P-502 X-API-Key).
"""
import time

import jwt
import pytest

from app.core.auth import JwksCache, JwksIndisponivelError, TokenInvalidoError, UsuarioAutenticado, api_key_valida
from tests.hub_auth_helpers import (
    CHAVE_PRIVADA,
    CHAVE_PRIVADA_INTRUSA,
    KID,
    FetcherFalso,
    RelogioFalso,
    _b64,
    _claims,
    _jwk_publico,
    _token,
    _token_hs256_com_chave_publica,
    _token_sem_assinatura,
    _validador,
)


# --------------------------------------------------------------------------- #
# P-500 / P-501: validação do JWT RS256 via JWKS
# --------------------------------------------------------------------------- #
class TestJwtValidator:
    def test_token_valido_de_seller_expoe_email_role_e_cod_vendedor(self):
        usuario = _validador().validar(_token(role="SELLER", cod_vendedor="V042"))
        assert usuario == UsuarioAutenticado(
            email="pessoa@fitoherb.com.br", role="SELLER", cod_vendedor="V042"
        )

    def test_cod_vendedor_e_ignorado_fora_de_seller(self):
        usuario = _validador().validar(_token(role="ADMIN", cod_vendedor="V042"))
        assert usuario.cod_vendedor is None

    @pytest.mark.parametrize(
        "token",
        [
            pytest.param(lambda: _token(chave_privada=CHAVE_PRIVADA_INTRUSA), id="assinatura-forjada"),
            pytest.param(_token_sem_assinatura, id="alg-none"),
            pytest.param(_token_hs256_com_chave_publica, id="alg-hs256"),
            pytest.param(lambda: _token(exp=int(time.time()) - 120), id="expirado"),
            pytest.param(lambda: _token(iss="https://api-qa.fitoherb.test"), id="iss-errado"),
            pytest.param(lambda: _token(aud="outro-sistema"), id="aud-errada"),
            pytest.param(lambda: _token(exp=None), id="sem-exp"),
            pytest.param(lambda: _token(role="HACKER"), id="role-desconhecida"),
            pytest.param(lambda: _token(sub=None), id="sem-sub"),
            pytest.param(lambda: _token(kid="kid-inexistente"), id="kid-desconhecido"),
            pytest.param(lambda: "nao-e-um-jwt", id="lixo"),
        ],
    )
    def test_tokens_invalidos_sao_rejeitados(self, token):
        with pytest.raises(TokenInvalidoError):
            _validador().validar(token())

    def test_token_sem_kid_e_rejeitado(self):
        token = jwt.encode(_claims(), CHAVE_PRIVADA, algorithm="RS256")
        with pytest.raises(TokenInvalidoError):
            _validador().validar(token)


class TestJwksCache:
    def test_reutiliza_jwks_por_5_minutos_e_recarrega_depois(self):
        fetcher = FetcherFalso({"keys": [_jwk_publico(CHAVE_PRIVADA, KID)]})
        relogio = RelogioFalso()
        cache = JwksCache(fetcher=fetcher, ttl_segundos=300, relogio=relogio)

        cache.chave(KID)
        relogio.agora += 299
        cache.chave(KID)
        assert fetcher.chamadas == 1

        relogio.agora += 2
        cache.chave(KID)
        assert fetcher.chamadas == 2

    def test_kid_desconhecido_refaz_o_fetch_uma_vez(self):
        jwks_antigo = {"keys": [_jwk_publico(CHAVE_PRIVADA, KID)]}
        jwks_rotacionado = {"keys": [_jwk_publico(CHAVE_PRIVADA_INTRUSA, "chave-nova")]}
        fetcher = FetcherFalso(jwks_antigo, jwks_rotacionado)
        cache = JwksCache(fetcher=fetcher, relogio=RelogioFalso())

        cache.chave(KID)
        assert cache.chave("chave-nova") is not None
        assert fetcher.chamadas == 2

    def test_kid_inexistente_nao_martela_o_jwks(self):
        fetcher = FetcherFalso({"keys": [_jwk_publico(CHAVE_PRIVADA, KID)]})
        cache = JwksCache(fetcher=fetcher, relogio=RelogioFalso())

        for _ in range(5):
            assert cache.chave("kid-inexistente") is None
        assert fetcher.chamadas <= 2

    def test_falha_no_fetch_mantem_chaves_anteriores(self):
        relogio = RelogioFalso()
        respostas = [{"keys": [_jwk_publico(CHAVE_PRIVADA, KID)]}]

        def fetcher():
            if respostas:
                return respostas.pop()
            raise ConnectionError("jwks fora do ar")

        cache = JwksCache(fetcher=fetcher, relogio=relogio)
        cache.chave(KID)
        relogio.agora += 600
        assert cache.chave(KID) is not None


    def test_s02_chaves_vencidas_ha_mais_de_24h_falham_fechado(self):
        relogio = RelogioFalso()
        estado = {"falhar": False}

        def fetcher():
            if estado["falhar"]:
                raise ConnectionError("jwks fora do ar")
            return {"keys": [_jwk_publico(CHAVE_PRIVADA, KID)]}

        cache = JwksCache(fetcher=fetcher, relogio=relogio)
        cache.chave(KID)
        estado["falhar"] = True
        relogio.agora += 23 * 3600
        assert cache.chave(KID) is not None
        relogio.agora += 3600
        with pytest.raises(JwksIndisponivelError):
            cache.chave(KID)

    def test_s03_jwk_malformado_nao_descarta_o_set(self):
        jwks = {"keys": [
            {"kty": "RSA", "kid": "quebrada", "n": "!!", "e": "AQAB"},
            {"kty": "RSA", "kid": "incompleta"},
            _jwk_publico(CHAVE_PRIVADA, KID),
        ]}
        cache = JwksCache(fetcher=FetcherFalso(jwks), relogio=RelogioFalso())
        assert cache.chave(KID) is not None
        assert cache.chave("quebrada") is None


# --------------------------------------------------------------------------- #
# P-502: credencial de serviço (X-API-Key)
# --------------------------------------------------------------------------- #
class TestApiKey:
    def test_aceita_qualquer_chave_da_lista(self):
        assert api_key_valida("b", "a, b ,c")

    @pytest.mark.parametrize("informada,configuradas", [("x", "a,b"), ("", "a"), ("a", ""), ("a", " , ")])
    def test_rejeita_chave_invalida_ou_lista_vazia(self, informada, configuradas):
        assert not api_key_valida(informada, configuradas)


# --------------------------------------------------------------------------- #
# S-01: entradas hostis nunca escapam como 500
# --------------------------------------------------------------------------- #
class TestEntradasHostis:
    def test_header_muito_aninhado_vira_token_invalido(self):
        """GHSA-8wjv-2p76-3863: RecursionError no parse do header."""
        cabecalho = _b64(("[" * 100_000 + "]" * 100_000).encode())
        with pytest.raises(TokenInvalidoError):
            _validador().validar(f"{cabecalho}.e30.x")

    def test_token_acima_de_8_kb_e_rejeitado_antes_do_parse(self):
        token = _token(name="x" * 9000)
        with pytest.raises(TokenInvalidoError):
            _validador().validar(token)

    @pytest.mark.parametrize("token", ["a.b.c", "....", "e30", "\x00\x00.\x00.\x00", "eyJhbGciOiJSUzI1NiJ9.!!!.###"])
    def test_lixo_estrutural_vira_token_invalido(self, token):
        with pytest.raises(TokenInvalidoError):
            _validador().validar(token)


# --------------------------------------------------------------------------- #
# S-04: configuração da autenticação validada na inicialização
# --------------------------------------------------------------------------- #
class TestConfiguracaoAuth:
    @pytest.fixture(autouse=True)
    def _limpa_env(self, monkeypatch):
        for nome in ("AUTH_ENFORCED", "AUTH_JWKS_URL", "AUTH_ISSUER"):
            monkeypatch.delenv(nome, raising=False)

    @staticmethod
    def _settings(**valores):
        from app.core.config import Settings

        return Settings(_env_file=None, **valores)

    @pytest.mark.parametrize(
        "url",
        [
            "https://api.fitoherb.com.br/.well-known/jwks.json",
            "http://localhost:8080/.well-known/jwks.json",
            "http://127.0.0.1:8080/.well-known/jwks.json",
            "",
        ],
    )
    def test_jwks_url_aceita_https_e_localhost(self, url):
        assert self._settings(AUTH_JWKS_URL=url).AUTH_JWKS_URL == url

    @pytest.mark.parametrize(
        "url",
        [
            "http://api.fitoherb.com.br/.well-known/jwks.json",
            "http://localhost.evil.com/jwks.json",
            "ftp://api.fitoherb.com.br/jwks.json",
            "https:///sem-host",
            "api.fitoherb.com.br/jwks.json",
        ],
    )
    def test_jwks_url_rejeita_http_remoto_e_esquemas_estranhos(self, url):
        from pydantic import ValidationError

        with pytest.raises(ValidationError):
            self._settings(AUTH_JWKS_URL=url)

    @pytest.mark.parametrize(
        "valores",
        [
            {"AUTH_JWKS_URL": "", "AUTH_ISSUER": "https://api.fitoherb.com.br"},
            {"AUTH_JWKS_URL": "https://api.fitoherb.com.br/.well-known/jwks.json", "AUTH_ISSUER": ""},
        ],
    )
    def test_flag_ligada_sem_url_ou_issuer_falha_na_inicializacao(self, valores):
        from pydantic import ValidationError

        with pytest.raises(ValidationError):
            self._settings(AUTH_ENFORCED=True, **valores)

    def test_flag_ligada_com_configuracao_completa(self):
        cfg = self._settings(
            AUTH_ENFORCED=True,
            AUTH_JWKS_URL="https://api.fitoherb.com.br/.well-known/jwks.json",
            AUTH_ISSUER="https://api.fitoherb.com.br",
        )
        assert cfg.AUTH_ENFORCED is True
