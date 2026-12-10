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
