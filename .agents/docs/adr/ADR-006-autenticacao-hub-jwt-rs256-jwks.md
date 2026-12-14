# ADR-006: Autenticação do Hub Fitoherb no fitoherb-ai (JWT RS256 via JWKS + X-API-Key)

> **Status:** Aceito
> **Data:** 2026-12-10
> **Autor:** Desenvolvedor (Fase 3 do plano Hub por cargo)
> **Localização Mandatória:** `.agents/docs/adr/ADR-006-autenticacao-hub-jwt-rs256-jwks.md`
> **Contrato:** `auth-hub.md` (sessão compartilhada do hub, emitida pelo backend-v2) · Regras: `business_rules/hub.md` (P-500 a P-505)

---

## 1. Contexto do Problema
O fitoherb-ai não tinha autenticação. As rotas `/routing/*` (aba Rotas do admin) ficavam abertas para qualquer cliente. O Hub por cargo centraliza o login no backend-v2, que emite um JWT RS256 de 15 minutos no cookie `fh_access` (domínio `fitoherb.com.br`) e publica a chave pública em `/.well-known/jwks.json`. A IA precisa validar essa sessão sem guardar segredo de emissão e aceitar chamadas servidor a servidor (backend-v2 e o futuro `vendedor.`). A aba Rotas não pode quebrar durante a transição.

---

## 2. Decisão Arquitetural
- **Validação local por chave pública:** `PyJWT[crypto]==2.15.1` (a 2.13.0 tinha advisories, S-01) valida o token com algoritmo **fixo RS256**. `none` e HS256 são rejeitados antes da verificação, o que evita a confusão de algoritmo com a chave pública. Claims obrigatórias: `iss` (= `AUTH_ISSUER`), `aud` (= `fitoherb`), `exp`, `iat` e `sub`. O `kid` também é obrigatório, com tolerância de relógio de 30 s.
- **JWKS em cache** (`AUTH_JWKS_URL`): TTL de 5 min. Um `kid` desconhecido força um único refetch, limitado a um por 30 s, para que tokens com `kid` aleatório não gerem DoS no backend. Se o JWKS falhar, as chaves já carregadas continuam valendo. Se nenhuma chave foi carregada, a resposta é 503.
- **Leitura do token:** `Authorization: Bearer` (servidor a servidor e testes) ou o cookie `AUTH_COOKIE_NAME` (padrão `fh_access`; QA `fh_access_qa`).
- **Credencial de serviço:** o header `X-API-Key` é comparado em tempo constante com cada chave de `SERVICE_API_KEYS` (lista separada por vírgula). A comparação usa digests SHA-256 e percorre a lista inteira. Quando o header vem com uma chave inválida, a resposta é 401, mesmo com token válido na requisição.
- **Autorização:** `/routing/*` aceita `role` ADMIN ou SELLER, ou a credencial de serviço. A decisão olha só a claim `role`. `/health` e `/chat/*` não mudam.
- **Flag `AUTH_ENFORCED`** (padrão `false`): enquanto estiver desligada, nada é exigido e o comportamento atual se mantém.
- **CORS:** lista explícita de origens com `allow_credentials=True`, sem o curinga `"*"`.
- **Endurecimento pós-revisão de segurança (`reviews/hub-security.md`):** token limitado a 8 KB e erros de parse sempre viram 401 (S-01); chaves em cache valem no máximo 24 h sem atualização (S-02); um JWK malformado é ignorado individualmente (S-03); `AUTH_JWKS_URL` só aceita https (localhost liberado) e a flag ligada sem configuração impede a inicialização (S-04); `BACKEND_CORS_ORIGINS` validado (S-05); `X-Requested-With` obrigatório em métodos não seguros com cookie (S-06).
- **Sem logs sensíveis:** nenhum log de token ou chave. Os logs registram só o motivo genérico da rejeição.

---

## 3. Alternativas Consideradas
1. **Segredo HS256 compartilhado:** descartado. Quem valida também conseguiria emitir tokens de ADMIN.
2. **Introspecção a cada requisição (`/auth/me`):** descartado. Acrescenta latência e acopla a disponibilidade da IA à do backend. O JWKS em cache resolve isso localmente.
3. **`python-jose` / `authlib`:** descartados. PyJWT já estava no ambiente, é mantida e cobre RS256 e JWK com uma dependência mínima.

---

## 4. Consequências e Trade-offs
- **Pontos Positivos:**
  - A IA guarda só a chave pública. Um token de QA não vale em produção, porque `iss` e o par de chaves são diferentes.
  - A ativação é gradual pela flag, sem quebrar a aba Rotas.
- **Pontos Negativos / Débito Técnico Aceito:**
  - **Antes de ligar `AUTH_ENFORCED` em produção:** hoje o frontend chama `/routing/*` **direto do navegador** (`commercial-routing.service.ts`), não pelo backend. Antes de ligar a flag, a IA precisa estar em `ai.fitoherb.com.br`, senão o cookie de `fitoherb.com.br` não chega. O frontend também precisa usar `withCredentials`. As configurações `AUTH_JWKS_URL`/`AUTH_ISSUER` são necessárias. O frontend também precisa enviar `X-Requested-With: XMLHttpRequest` nos POST. O `X-API-Key` serve só para chamadas servidor a servidor e nunca deve ir para o navegador.
  - Após uma rotação de chave, o refetch forçado fica limitado a um a cada 30 s.
  - A remoção do `"*"` do CORS limita as chamadas a partir do navegador às origens listadas. Outras origens podem ser liberadas pela env `BACKEND_CORS_ORIGINS` (JSON).
  - O chat público continua sem login e sem rate limit. Fica registrado como dívida técnica.
