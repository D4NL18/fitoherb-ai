# Parecer de Segurança — Hub por cargo, Fase 3 (fitoherb-ai)

> **Etapa:** 4, Auditoria de Segurança (Red Team), com reauditoria das correções
> **Branch:** `feat/hub-por-cargo`
> **Escopo inicial:** `be3089e`, `d212444`, `35937f1`, `240d2a7`
> **Correções reauditadas:** `f88d6d6` (S-01), `cf78a21` (S-02), `8e6e294` (S-03), `13701f5` (S-04), `652f1db` (S-05), `27de8f1` (S-06), `6cd2801` (docs)
> **Referências:** contrato `auth-hub.md`, `business_rules/hub.md` (P-500 a P-505), ADR-006, `rules/security-anti-patterns.md`
> **Data:** 2026-12-10

## Veredito: APROVADO

Os seis achados da primeira rodada foram corrigidos e verificados com testes ofensivos. Sobra apenas uma exposição que já existia antes desta branch e vale enquanto `AUTH_ENFORCED=false` (seção 3). Ela é condição para ligar a flag, mas não bloqueia esta release.

Histórico: a primeira rodada deu BLOQUEADO por S-01 (PyJWT 2.13.0 com advisories e `RecursionError` alcançável, que gerava 500).

---

## 1. Achados e status

| ID | Severidade | Local original | Correção aplicada | Verificação | Status |
|---|---|---|---|---|---|
| S-01 | Média (era bloqueante) | `requirements.txt:10`, `app/core/auth.py` (parse do token) | `PyJWT[crypto]==2.15.1`. Token com mais de 8 KB vira 401. `ValueError`, `TypeError` e `RecursionError` também são convertidos em `TokenInvalidoError` no header e no `decode`. | O header aninhado agora retorna **401** (antes 500). `RecursionError` simulado abaixo do limite também resulta em 401. O OSV não aponta **nenhum** advisory para `pyjwt==2.15.1`. Todos os 15 IDs listados antes (GHSA-2gx3, 42vr, 8wjv, 9j54, 9v7f, ffc3, gvp8, hxm8, jwrc, p4g4, pxh4, r6x4, w2cx, w6j9, x33g) afetam até a 2.13.0 ou a 2.14.x. O GHSA-gvp8 tem `last_affected: 2.13.0`. A versão instalada no ambiente é 2.15.1. | Corrigido |
| S-02 | Baixa | `app/core/auth.py` (`JwksCache`) | `idade_maxima_segundos=24h`. Passado esse prazo sem atualização, o cache descarta as chaves e lança `JwksIndisponivelError` (503). | Teste invertido: com 23 h de JWKS fora do ar, a chave continua aceita (P-501). Com 25 h e com 7 dias, a resposta é 503. Quando o JWKS volta, o cache se recupera sozinho depois do intervalo de 30 s. | Corrigido |
| S-03 | Baixa | `app/core/auth.py` (`_extrair_chaves_rs256`) | `try/except` em cada `from_jwk`. O log registra `kid` truncado em 64 caracteres e o tipo do erro, sem o material da chave. | Teste invertido: um set com um JWK quebrado e a chave `nova` passa a aceitar `nova`, e a chave quebrada é ignorada. | Corrigido |
| S-04 | Baixa | `app/core/config.py` (`AUTH_JWKS_URL`) | `field_validator` aceita `https://`, e `http://` só para `localhost`/`127.0.0.1`. Com `AUTH_ENFORCED=true`, a aplicação não inicia sem `AUTH_JWKS_URL` e `AUTH_ISSUER`. | Rejeitados: `http://` remoto, `http://169.254.169.254`, `ftp:`, `file:`, `gopher:` e `https://` sem host. Flag ligada com configuração incompleta resulta em erro. | Corrigido |
| S-05 | Baixa | `app/core/config.py` (`BACKEND_CORS_ORIGINS`) | `field_validator` rejeita `*`, `http` remoto, path, query, fragmento e userinfo. | Rejeitados: `["*"]` pela env, `https://*.fitoherb.com.br`, `http://fitoherb.com.br`, `null`, `https://user@...`, e `*` misturado com origens válidas. As origens hostis continuam sem ser refletidas. | Corrigido |
| S-06 | Baixa | `app/core/auth_dependencies.py` | Quando o token vem do cookie, métodos fora de `GET/HEAD/OPTIONS` exigem `X-Requested-With: XMLHttpRequest`. Caso contrário, a resposta é 403. | POST com cookie sem o header (Blob sem `Content-Type`) dá 403. Valores `xmlhttprequest`, `fetch` e vazio dão 403. Cookie com `Authorization: Basic` continua exigindo o header. Com o header correto, Bearer ou X-API-Key, o pedido passa pela autenticação. | Corrigido |

Observação sobre S-06: a ordem é validar o token primeiro e conferir CSRF depois. Por isso, um cookie inválido recebe 401 e um cookie válido sem o header recebe 403. Isso não vaza informação além do que o próprio cookie já indica.

## 2. Verificações que continuam aprovadas

- **Algoritmo:** só RS256, comparação sensível a maiúsculas. `none`, as variantes HS, PS, ES e RS384 são rejeitadas, assim como HS256 usando PEM ou JWK público como segredo. Os headers `jku`, `x5u` e `jwk` são ignorados. O JWKS vem só da URL configurada na env, e o fetch não segue redirects.
- **Claims:** `exp`, `iat`, `iss`, `aud` e `sub` são obrigatórios, com leeway de 30 s e respeito ao `nbf`. `iss` de QA ou com barra final é rejeitado. `role` precisa ser exatamente um dos três valores. `cod_vendedor` só existe para SELLER.
- **JWKS:** só entram chaves `kty=RSA`, `use=sig` e `alg=RS256`. Um flood de 600 `kid` aleatórios gerou no máximo 2 fetches (throttle de 30 s).
- **X-API-Key:** `hmac.compare_digest` sobre SHA-256, percorrendo a lista inteira. Uma chave inválida dá 401 mesmo quando acompanha um token válido.
- **Logs:** não aparecem token, assinatura, X-API-Key enviada ou configurada, nem o e-mail (`sub`), inclusive em DEBUG.
- **Erros:** as respostas 401, 403 e 503 trazem JSON genérico, sem stacktrace.
- **Bearer e cookie:** um Bearer inválido não cai para o cookie válido.

## 3. Exposição residual (pré-existente) com `AUTH_ENFORCED=false`

Não bloqueia: o comportamento é igual ao da `develop`, e o CORS já ficou mais restrito. Precisa de dono e data em `.agents/docs/tasks/` antes de ligar a flag em produção.

- `/api/v1/routing/*` está aberto. `search-address` e `reverse-geocode` funcionam como **proxy aberto** para Photon/Nominatim. **Recomendação:** rate limit por IP até ligar a flag.
- `/docs`, `/redoc` e `/openapi.json` estão públicos em produção. **Recomendação:** desativá-los fora de dev.
- `/api/v1/chat/*` não tem rate limit. A dívida já está registrada no ADR-006.

## 4. Evidências

- Testes ofensivos (scratchpad, fora do repositório, sem commit): `C:\Users\danie\AppData\Local\Temp\claude\s\649076314409\scratchpad\redteam\test_redteam_hub_auth.py`, **94 passed**. Os testes de S-02 e S-03 foram invertidos para confirmar a correção. Também foram acrescentados testes de S-01 (401), S-04, S-05 e S-06.
- Suíte completa do repositório: **171 passed**.
- OSV `pyjwt==2.15.1`: 0 advisories. `cryptography` 50.0.2: 0 advisories.
