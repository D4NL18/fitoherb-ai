from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from typing import List
from urllib.parse import urlsplit

HOSTS_LOCAIS = frozenset({"localhost", "127.0.0.1"})


def _url_segura(url: str) -> bool:
    """https:// com host, ou http:// apenas para localhost/127.0.0.1 (desenvolvimento)."""
    partes = urlsplit(url)
    if not partes.hostname:
        return False
    return partes.scheme == "https" or (partes.scheme == "http" and partes.hostname in HOSTS_LOCAIS)


class Settings(BaseSettings):
    PROJECT_NAME: str = "Fitoherb AI Routing Service"
    VERSION: str = "1.0.0"
    API_V1_STR: str = "/api/v1"
    
    # OSRM Provider
    OSRM_BASE_URL: str = "https://router.project-osrm.org"
    OSRM_TIMEOUT_SECONDS: float = 10.0
    
    # CORS (P-505): lista explícita, sem "*", pois allow_credentials=True com cookie de sessão
    BACKEND_CORS_ORIGINS: List[str] = [
        "http://localhost:4200",
        "http://localhost:4203",
        "http://localhost:8080",
        "https://fitoherb.web.app",
        "https://fitoherb.firebaseapp.com",
        "https://fitoherb.com.br",
        "https://www.fitoherb.com.br",
        "https://qa.fitoherb.com.br",
        "https://vendedor.fitoherb.com.br",
    ]
    
    # Fallback Headquarter: Fitoherb Lauro de Freitas - BA
    FITOHERB_HQ_LAT: float = -12.8992
    FITOHERB_HQ_LON: float = -38.3242
    FITOHERB_HQ_ADDRESS: str = "Rua Itaeté, 434 - Pitangueiras, Lauro de Freitas - BA, CEP: 42701-360"
    
    # Fixed Optimized Genetic Algorithm Hyperparameters (Regra P-103)
    GA_POPULATION_SIZE: int = 50
    GA_GENERATIONS: int = 35
    GA_MUTATION_RATE: float = 0.20
    GA_CROSSOVER_RATE: float = 0.85
    GA_ELITISM_COUNT: int = 2

    # Catalog refresh TTL (auto-cura passiva Scale-to-Zero)
    CATALOG_REFRESH_TTL_SECONDS: int = 3600

    # Autenticação do Hub Fitoherb (P-500 a P-504, ADR-006)
    # Desligada por padrão: só vale após o backend/frontend enviarem credenciais.
    AUTH_ENFORCED: bool = False
    AUTH_JWKS_URL: str = ""
    AUTH_ISSUER: str = ""
    AUTH_AUDIENCE: str = "fitoherb"
    AUTH_COOKIE_NAME: str = "fh_access"
    AUTH_JWKS_CACHE_SECONDS: int = 300
    # Lista separada por vírgula de chaves de serviço aceitas em X-API-Key
    SERVICE_API_KEYS: str = ""

    @field_validator("BACKEND_CORS_ORIGINS")
    @classmethod
    def _origens_cors_explicitas(cls, origens: List[str]) -> List[str]:
        # S-05: com allow_credentials=True, "*" faria o Starlette refletir qualquer origem.
        for origem in origens:
            partes = urlsplit(origem)
            invalida = (
                "*" in origem
                or not _url_segura(origem)
                or partes.path not in ("", "/")
                or partes.query
                or partes.fragment
                or partes.username
            )
            if invalida:
                raise ValueError(
                    "BACKEND_CORS_ORIGINS aceita só origens explícitas https:// (http:// só para localhost)."
                )
        return origens

    @field_validator("AUTH_JWKS_URL")
    @classmethod
    def _jwks_url_https(cls, url: str) -> str:
        # S-04: JWKS por http remoto permitiria MITM com injeção de chave (forja de ADMIN).
        if url and not _url_segura(url):
            raise ValueError("AUTH_JWKS_URL deve usar https:// (http:// só para localhost).")
        return url

    @model_validator(mode="after")
    def _auth_ligada_exige_configuracao(self) -> "Settings":
        # S-04: com a proteção ligada, configuração incompleta impede a inicialização.
        if self.AUTH_ENFORCED and not (self.AUTH_JWKS_URL and self.AUTH_ISSUER):
            raise ValueError("AUTH_ENFORCED=true exige AUTH_JWKS_URL e AUTH_ISSUER.")
        return self

    model_config = SettingsConfigDict(env_file=".env", case_sensitive=True, extra="allow")

settings = Settings()
