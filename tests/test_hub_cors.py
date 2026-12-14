"""
CORS com credenciais para os subdomínios do Hub (P-505).
"""
import pytest
from fastapi.testclient import TestClient

from app.main import app
from tests.hub_auth_helpers import ROTA_PROTEGIDA


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


# --------------------------------------------------------------------------- #
# P-505: CORS com credenciais para os subdomínios do hub
# --------------------------------------------------------------------------- #
class TestCors:
    @pytest.mark.parametrize(
        "origem", ["https://vendedor.fitoherb.com.br", "https://fitoherb.com.br"]
    )
    def test_origem_do_hub_recebe_credenciais(self, client, origem):
        resposta = client.options(
            ROTA_PROTEGIDA,
            headers={"Origin": origem, "Access-Control-Request-Method": "GET"},
        )
        assert resposta.headers.get("access-control-allow-origin") == origem
        assert resposta.headers.get("access-control-allow-credentials") == "true"

    def test_origem_desconhecida_nao_e_refletida(self, client):
        resposta = client.options(
            ROTA_PROTEGIDA,
            headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"},
        )
        assert resposta.headers.get("access-control-allow-origin") not in ("https://evil.example", "*")


class TestValidacaoOrigensCors:
    """S-05: a env BACKEND_CORS_ORIGINS não pode reabrir o CORS com credenciais."""

    @staticmethod
    def _settings(origens):
        from app.core.config import Settings

        return Settings(_env_file=None, BACKEND_CORS_ORIGINS=origens)

    def test_lista_padrao_e_valida(self, monkeypatch):
        monkeypatch.delenv("BACKEND_CORS_ORIGINS", raising=False)
        from app.core.config import Settings

        assert "https://vendedor.fitoherb.com.br" in Settings(_env_file=None).BACKEND_CORS_ORIGINS

    @pytest.mark.parametrize(
        "origem",
        [
            "*",
            "https://*.fitoherb.com.br",
            "http://fitoherb.com.br",
            "http://localhost.evil.com",
            "null",
            "fitoherb.com.br",
            "https://fitoherb.com.br/caminho",
        ],
    )
    def test_rejeita_curinga_http_remoto_e_origem_malformada(self, origem):
        from pydantic import ValidationError

        with pytest.raises(ValidationError):
            self._settings(["https://fitoherb.com.br", origem])

    @pytest.mark.parametrize("origem", ["http://localhost:4200", "http://127.0.0.1:8080", "https://qa.fitoherb.com.br"])
    def test_aceita_https_e_localhost(self, origem):
        assert self._settings([origem]).BACKEND_CORS_ORIGINS == [origem]
