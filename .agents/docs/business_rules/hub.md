# Regras de Negócio: Hub Fitoherb — Autenticação no fitoherb-ai

> **Localização Mandatória:** `.agents/docs/business_rules/hub.md`
> **Responsável:** Desenvolvedor (Fase 3 do plano Hub por cargo)
> **Referências:** contrato `auth-hub.md` (compartilhado entre os 5 repos), `adr/ADR-006-autenticacao-hub-jwt-rs256-jwks.md`

---

## 1. Contexto e Objetivo
- **Objetivo:** aceitar a sessão única do Hub (JWT RS256 emitido pelo backend-v2) e a credencial de serviço para proteger a roteirização, sem alterar o chat público nem o healthcheck.
- **Atores:** ADMIN, SELLER, USER (cargos do hub), backend-v2 e `vendedor.` (chamadas servidor a servidor).

---

## 2. Catálogo de Regras de Negócio (P-XXX)

### `P-500`: Token de acesso só RS256, com claims verificadas
- **Declaração Mandatória:** O sistema DEVE aceitar apenas JWT com `alg=RS256` e `kid` presente. A assinatura deve ser válida pela chave do JWKS, `iss` = `AUTH_ISSUER`, `aud` = `fitoherb`, e `exp`, `iat` e `sub` são obrigatórios. `role` deve estar em `ADMIN | USER | SELLER`. O sistema NÃO DEVE aceitar `none`, HS256 ou outro algoritmo.
- **Limite:** token acima de 8 KB ou malformado (inclusive header muito aninhado) → `401`, nunca `500` (S-01).
- **Resultado Esperado:** `UsuarioAutenticado{email=sub, role, cod_vendedor}`. `cod_vendedor` só é preenchido para SELLER e é ignorado nos demais cargos.
- **Exceção:** `401` `"Sessão ausente ou expirada. Faça login novamente."` com `WWW-Authenticate: Bearer`.

### `P-501`: Chaves públicas em cache
- **Declaração Mandatória:** O sistema DEVE manter o JWKS (`AUTH_JWKS_URL`) em cache por 5 min. Em `kid` desconhecido, DEVE refazer o fetch uma vez, no máximo uma vez a cada 30 s. Em falha de rede, DEVE manter as chaves já carregadas por no máximo 24 h desde a última carga bem-sucedida. Depois disso, DEVE descartá-las (fail-closed, S-02). Um JWK malformado DEVE ser ignorado sem descartar os demais (S-03). `AUTH_JWKS_URL` DEVE usar `https://` (`http://` só para localhost) (S-04).
- **Exceção:** sem nenhuma chave carregada → `503` `"Serviço de autenticação indisponível. Tente novamente em instantes."`.

### `P-502`: Credencial de serviço
- **Declaração Mandatória:** O header `X-API-Key` DEVE ser comparado em tempo constante com cada chave de `SERVICE_API_KEYS` (separadas por vírgula). Lista vazia não aceita nenhuma chave. Uma chave inválida resulta em `401`, mesmo que haja token válido na requisição.

### `P-503`: Ativação por flag
- **Declaração Mandatória:** As exigências de P-504 só valem com `AUTH_ENFORCED=true`. O padrão é `false`, que preserva o comportamento atual (rotas abertas). Com a flag ligada e `AUTH_JWKS_URL` ou `AUTH_ISSUER` vazios, a aplicação NÃO DEVE inicializar (S-04).

### `P-504`: Acesso à roteirização (`/api/v1/routing/*`)
- **Declaração Mandatória:** O acesso é permitido para `role` ADMIN ou SELLER (cookie `AUTH_COOKIE_NAME` ou `Authorization: Bearer`) ou para `X-API-Key` válida. A decisão usa só a claim `role`. `/health`, `/api/v1/health` e `/api/v1/chat/*` continuam públicos.
- **CSRF (S-06, contrato §5):** com sessão vinda do cookie, `POST/PUT/PATCH/DELETE` exigem `X-Requested-With: XMLHttpRequest`. Sem o header → `403`. Bearer e `X-API-Key` são isentos.
- **Exceção:** USER → `403` `"Seu cargo não tem acesso a este serviço."`. Sem credencial ou com credencial inválida → `401`.

### `P-505`: CORS com credenciais
- **Declaração Mandatória:** As origens permitidas DEVEM ser listadas explicitamente, sem `"*"` e com `allow_credentials=True`. A env `BACKEND_CORS_ORIGINS` é validada e rejeita curinga, `http://` remoto, `null` e origens com caminho (S-05). A lista inclui `fitoherb.com.br`, `www.`, `qa.`, `vendedor.`, os domínios do Firebase e `localhost:4200/8080`.

### Segurança transversal
- Nenhum log de token, cookie ou `X-API-Key`. Os logs registram só o motivo genérico da rejeição.

---

## 3. Enquadramento LGPD & Privacidade

| Dado / Atributo | Classificação LGPD | Base Legal Aplicada | Finalidade |
| :--- | :--- | :--- | :--- |
| `email` (claim `sub`) | Dado Pessoal | Execução de Contrato (Art. 7º, V) | Identificar o colaborador autenticado. Não é persistido nem logado. |
| `cod_vendedor` | Identificador interno | Legítimo Interesse (Art. 7º, IX) | Restringir dados ao próprio vendedor (uso futuro). Não é persistido. |

---

## 4. Matriz de Cenários (`AUTH_ENFORCED=true`)

| ID | Cenário | Esperado | HTTP |
| :--- | :--- | :--- | :--- |
| C-01 | Token ADMIN ou SELLER válido (Bearer ou cookie) | Acesso | 200 |
| C-02 | Token USER válido | Negado | 403 |
| C-03 | Sem token e sem chave | Negado | 401 |
| C-04 | Assinatura forjada, `alg` none/HS256, expirado, `iss` de QA, `aud` errada | Negado | 401 |
| C-05 | `X-API-Key` válida | Acesso | 200 |
| C-06 | `X-API-Key` inválida (com ou sem token) | Negado | 401 |
| C-07 | `AUTH_ENFORCED=false`, sem credencial | Acesso (como antes) | 200 |
| C-09 | POST com cookie sem `X-Requested-With` | Negado | 403 |
| C-10 | JWKS sem atualizar há mais de 24 h | Negado | 503 |
| C-08 | `/health` e `/chat/*` sem credencial | Inalterado | 200 |

Testes: `tests/test_hub_auth.py`, `tests/test_hub_auth_routing.py`, `tests/test_hub_cors.py`.

---

## 5. Critérios de Aceitação (DoD)
- [x] P-500 a P-505 cobertos por testes automatizados.
- [x] Flag desligada mantém a suíte existente verde.
- [x] Nenhum segredo, token ou chave em log.
- [ ] Ligar `AUTH_ENFORCED` em produção só depois de: IA em `ai.fitoherb.com.br`, frontend com `withCredentials`, `AUTH_JWKS_URL`/`AUTH_ISSUER` configurados (ADR-006 §4).
