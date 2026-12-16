# 0001. Isolar caches por tenant e proibir cache compartilhado para perguntas pessoais

- Status: aceita
- Data: 2026-12-14
- Nível: solução

## Contexto

Dois incidentes críticos foram causados diretamente pelos caches de resposta (`answer_cache` e `semantic_cache`):

- **INC-01:** um colaborador da Metalúrgica Boreal recebeu o valor do vale-refeição da Padaria Estrela (`R$ 35,00`, fonte `vale-refeicao`) via `semantic_cache`, porque as tabelas e consultas de cache não incluíam `tenant_id`.
- **INC-02:** Carlos recebeu o saldo de férias da Ana (`18 dias` em vez de `7 dias`) via `exact_cache`, e alterações posteriores no `hr-fake` não apareciam nas perguntas seguintes porque respostas pessoais eram gravadas e servidas pelo cache compartilhado.

Restrição não negociável: os caches exato e semântico precisam continuar ativos para perguntas reaproveitáveis (políticas da mesma empresa).

## Opções consideradas

1. Desligar os caches exato e semântico.
2. Incluir `tenant_id` em ambos os caches e `employee_id` + TTL curto para perguntas pessoais.
3. Incluir `tenant_id` na chave e no filtro de ambos os caches (`answer_cache` e `semantic_cache`) e fazer bypass total de cache (nem leitura nem gravação) para perguntas pessoais (`hr.is_personal(question)`).

## Decisão

Adotar a **opção 3**:

- `answer_cache` passa a ter chave primária composta `(tenant_id, cache_key)` com `cache_key = sha256(f"{tenant_id}:{normalize(question)}")`.
- `semantic_cache` ganha coluna `tenant_id` e a consulta vetorial filtra explicitamente `WHERE tenant_id = %s`.
- Antes de consultar os caches em `POST /ask`, a aplicação avalia `personal = bool(x_employee_id and hr.is_personal(question))`. Quando `personal` é verdadeiro, a requisição pula a leitura e a gravação dos caches e consulta sempre o `hr-fake` atualizado.

A opção 1 viola a restrição de custo e desempenho. A opção 2 ainda serviria saldos desatualizados durante o TTL quando o RH altera dados no `hr-fake`, falhando no critério de frescor do INC-02.

## Consequências

- **Positivas:** elimina vazamento cross-tenant e cross-user; garante frescor imediato de dados do `hr-fake`; preserva economia de chamadas ao modelo para políticas consultadas por colegas da mesma empresa.
- **Negativas:** perguntas pessoais sempre chamam o modelo (custo mitigado pelo prompt caching do ADR 0003); mudança de schema exige subir com volume limpo (`docker compose down -v`).

## Evidência

- Código: `app/assistant/db.py`, `app/assistant/cache.py`, `app/assistant/main.py`.
- Incidentes cobertos: `docs/incidents/INC-01.md` e `docs/incidents/INC-02.md`.
- Itens da suíte: `inc01-vr-boreal-depois-da-estrela`, `inc02-saldo-ferias-carlos-depois-da-ana`, `inc02-saldo-ferias-atualizado-hr-fake`, `nonreg-cache-mesma-empresa`.
