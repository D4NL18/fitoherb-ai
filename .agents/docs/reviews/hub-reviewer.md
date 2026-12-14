# Code Review: Hub por cargo, Fase 3 (fitoherb-ai)

> **Etapa:** 4 (Quality Gate) · **Branch:** `feat/hub-por-cargo` · **Base:** `origin/develop`
> **Commits revisados:** `be3089e`, `d212444`, `35937f1`, `240d2a7`
> **Referências:** `../../../.agents/docs/api_contracts/auth-hub.md`, `../../../.agents/docs/tasks/hub-fitoherb.md` (Fase 3), `C:/Users/danie/.claude/rules/`
> **Data:** 2026-12-10

## Veredito: APROVADO

Nenhum achado bloqueante. Há 8 observações não bloqueantes, listadas na seção 3, que podem ser tratadas neste PR ou em débito técnico.

---

## 1. Verificações executadas

| Item | Resultado |
| :--- | :--- |
| `pytest` (suíte completa) | **129 passed** em 6,5 s |
| `git diff --check` | sem problemas de espaço em branco |
| Conventional Commits | Os 4 commits seguem `tipo(escopo): [P-XXX] descrição`, com corpo explicativo e atribuição. Os commits são atômicos: núcleo de auth, proteção da rota, CORS e docs. |
| Docs só em `.agents/docs/` | Sim: `adr/ADR-006-...`, `business_rules/hub.md` e `.env.example`. Nada foi criado na raiz. |
| IDs P-500 a P-505 | Não colidem com outras regras do repositório. |
| `AUTH_ENFORCED=false` | A dependência retorna `None` antes de ler qualquer header (`auth_dependencies.py:90-91`). Os testes `TestFlagDesligada` cobrem o padrão `False`, a requisição sem credencial (200) e o token lixo ignorado (200). A suíte antiga segue verde. |
| PII/segredos em log | Os logs registram só o motivo genérico, o nome da exceção ou o path. O teste `test_nao_loga_token_nem_chave` cobre esse ponto. |

## 2. Conformidade com o contrato `auth-hub.md` e o plano

| Requisito | Status |
| :--- | :--- |
| Algoritmo RS256 fixo, `kid` obrigatório, `iss`/`aud=fitoherb`/`exp`/`iat`/`sub` exigidos | OK (`auth.py` `JwtValidator.validar`). `none` e HS256 são rejeitados antes do decode. |
| Autorização só pela claim `role` | OK. `cod_vendedor` só é aceito quando o cargo é SELLER. |
| JWKS com cache de 5 min e refetch uma vez em `kid` desconhecido | OK, com limitador anti-DoS de 30 s. |
| Cookie `AUTH_COOKIE_NAME` (QA `fh_access_qa`) e também `Authorization: Bearer` | OK |
| Chamada de API sem token retorna 401 e cargo sem permissão retorna 403 | OK. As mensagens não expõem dados. |
| Plano 3.2: `X-API-Key` própria | OK. A comparação usa digest SHA-256 e `hmac.compare_digest`, percorrendo a lista inteira. |
| Plano 3.3: `/routing/*` aceita ADMIN, SELLER ou serviço, atrás da flag | OK. A dependência está no `APIRouter` e cobre GET e POST. |
| Plano 3.4: chat sem mudança de acesso | OK. O teste `test_chat_continua_sem_login` cobre isso, e a dívida de rate limit está registrada no ADR-006 §4. |
| Plano 3.5: testes por cargo, token de QA em prod → 401, assinatura forjada → 401, flag desligada | Todos cobertos (`test_hub_auth.py`, `test_hub_auth_routing.py`). |

### CORS sem `"*"` e o chat público

O chat do site (`chat.service.ts`) chama `POST {aiUrl}/chat/messages`. O interceptor novo do frontend envia `withCredentials: true`. Fiz o preflight real contra a app com `TestClient`:

| Origin | Status | `Access-Control-Allow-Origin` | `Allow-Credentials` |
| :--- | :--- | :--- | :--- |
| `https://fitoherb.com.br` | 200 | `https://fitoherb.com.br` | `true` |
| `https://www.fitoherb.com.br` | 200 | `https://www.fitoherb.com.br` | `true` |
| `https://fitoherb-frontend-qa-...run.app` | 400 | — | — |

**Conclusão:** o chat público em `fitoherb.com.br` e em `www.` **não quebra**. Com credenciais, o navegador exige a origem exata, e a lista explícita é o que atende. O único risco está fora do escopo do chat em produção: o acesso pelo endereço `*.run.app` do frontend (QA ou prod) deixa de funcionar. Ver NB-1.

---

## 3. Achados não bloqueantes

| ID | Local | Achado | Sugestão |
| :--- | :--- | :--- | :--- |
| NB-1 | `app/core/config.py:14-23` | As URLs `*.run.app` dos frontends não estão na lista. Se o QA ainda for acessado pelo endereço do Cloud Run, e não por `qa.fitoherb.com.br`, o chat e a aba Rotas param de funcionar no QA. | Confirmar o domínio de QA na Fase 0. Se necessário, definir `BACKEND_CORS_ORIGINS` no `deploy-qa.yml` em vez de reintroduzir o `"*"`. |
| NB-2 | `app/core/auth.py:88-113` | O fetch HTTP do JWKS (timeout de 5 s) acontece com o `threading.Lock` adquirido. Na expiração do TTL, todas as requisições autenticadas ficam serializadas atrás de um GET lento. | Aceitável com a flag desligada. Antes de ligar, considerar buscar fora do lock (double-checked) ou reduzir o timeout. |
| NB-3 | `app/core/auth.py:111` | `except Exception` amplo. A intenção está comentada e o código loga só o tipo da exceção. | Restringir a `(httpx.HTTPError, ValueError, KeyError, jwt.PyJWTError)`. |
| NB-4 | `app/core/auth_dependencies.py:32-44` | Instâncias de `HTTPException` compartilhadas no módulo são relançadas, e `__traceback__` é mutado entre threads. | Usar fábricas (`def _erro_401() -> HTTPException`). |
| NB-5 | `app/core/auth_dependencies.py:30,89` | O retorno `Union[UsuarioAutenticado, str, None]` usa a string sentinela `"SERVICO"`. O tipo é fraco para quem consumir a dependência no futuro. | Usar um tipo `Principal` (ou um `UsuarioAutenticado` de serviço) quando houver consumidor. |
| NB-6 | `requirements.txt:10` | `PyJWT[crypto]==2.13.0` tem pin exato, enquanto o restante do arquivo usa faixas (`>=,<`). | Usar `PyJWT[crypto]>=2.13.0,<3.0.0` para manter o padrão. |
| NB-7 | `.agents/docs/.env.example` | O `.env.example` ficou em `.agents/docs/`. Isso não viola a governança, mas o `.gitignore` já prevê `!.env.example` na raiz, onde a ferramenta espera esse arquivo. | Manter ou mover para a raiz, a critério do time. Como é arquivo de configuração e não documentação, a raiz é aceitável. |
| NB-8 | `app/core/auth.py`, `auth_dependencies.py` | Os identificadores estão em português (`chave`, `validar`, `JwksCache._recarregar`), enquanto o restante do domínio `routing` usa inglês. O `GLOSSARY.md` usa `ROLE_*`, e o código segue a claim `role` do contrato (`ADMIN`/`USER`/`SELLER`), o que está correto. | Padronizar o idioma num refactor futuro. Não bloqueia. |

## 4. Pré-requisitos antes de ligar `AUTH_ENFORCED=true` (já registrados no ADR-006 §4)
- IA servida em `ai.fitoherb.com.br`, para que o cookie de `fitoherb.com.br` chegue a ela.
- `AUTH_JWKS_URL`, `AUTH_ISSUER` e `SERVICE_API_KEYS` em `deploy-*.yml` / Secret Manager. Hoje os workflows não definem essas variáveis.
- O backend-v2 envia `X-API-Key` nas chamadas servidor a servidor.
