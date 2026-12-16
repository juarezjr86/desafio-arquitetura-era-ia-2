# 0002. Remover chunks órfãos na reindexação e invalidar caches do tenant ao alterar a base

- Status: aceita
- Data: 2026-12-14
- Nível: solução

## Contexto

No **INC-03**, após o RH da Padaria Estrela remover o documento `auxilio-academia` via `DELETE /admin/documents/auxilio-academia`, o documento sumiu de `GET /admin/documents`, mas:

1. Perguntas repetidas continuaram devolvendo `R$ 80,00` via `exact_cache` / `semantic_cache`.
2. Perguntas inéditas continuaram devolvendo `R$ 80,00` via `model`, porque `knowledge.reindex()` só percorria os documentos ainda presentes em `documents` e deixava 2 chunks órfãos de `auxilio-academia` na tabela `chunks`.
3. O mesmo efeito de obsolescência ocorre quando o RH atualiza um documento existente (`POST /admin/documents`): os caches continuavam servindo a versão anterior.

## Opções consideradas

1. Apagar chunks apenas no `delete_document()` sem alterar `reindex()` e sem invalidar caches.
2. Fazer `reindex(tenant_id)` sincronizar completamente `chunks` com `documents` (incluindo remoção de órfãos) e invalidar `answer_cache` e `semantic_cache` do `tenant_id` em toda publicação, atualização ou revogação.
3. Rastrear dependências documento → entrada de cache para invalidação granular por `doc_id`.

## Decisão

Adotar a **opção 2**:

- `knowledge.reindex(tenant_id)` calcula `orphans = set(indexed.keys()) - current_ids` e remove todos os chunks órfãos daquele `tenant_id`, tornando a reindexação idempotente tanto para inclusões/alterações quanto para remoções.
- `publish_document` e `revoke_document` em `app/assistant/main.py` chamam `cache.invalidate_tenant(tenant_id)` após `reindex(tenant_id)`, apagando as entradas de `answer_cache` e `semantic_cache` apenas daquela empresa.

A opção 1 não garante idempotência de `reindex()` nem resolve respostas antigas em cache. A opção 3 adiciona complexidade desnecessária (respostas "não encontrei" ou de múltiplos documentos também dependem do conjunto da base) para um volume baixo de alterações feitas pelo RH.

## Consequências

- **Positivas:** índice vetorial e caches permanecem consistentes com a base oficial de documentos; alterações da Estrela não invalidam o cache da Boreal.
- **Negativas:** logo após uma publicação ou revogação do RH, as primeiras perguntas daquela empresa voltam a chamar o modelo para repovoar o cache (custo amortizado pelo prompt caching).

## Evidência

- Código: `app/assistant/knowledge.py` (`reindex`), `app/assistant/cache.py` (`invalidate_tenant`), `app/assistant/main.py` (`publish_document`, `revoke_document`).
- Incidente coberto: `docs/incidents/INC-03.md`.
- Itens da suíte: `inc03-auxilio-academia-revogado-cache`, `inc03-auxilio-academia-revogado-nova-pergunta`, `inc03-documento-atualizado-invalida-cache`.
