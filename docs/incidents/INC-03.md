# INC-03: Benefício revogado continua sendo oferecido

- **Relato original:** `incidents/INC-03-politica-revogada.md`
- **ADR da correção:** `docs/adr/0002-invalidacao-de-derivados-e-reindexacao.md`
- **Itens da suíte:** `inc03-auxilio-academia-revogado-cache`, `inc03-auxilio-academia-revogado-nova-pergunta`, `inc03-documento-atualizado-invalida-cache`

## Reprodução na aplicação recebida

A partir de um ambiente limpo (`docker compose down -v && docker compose up -d --build --wait`):

```bash
curl -s localhost:8000/ask -H "Authorization: Bearer tok-ana" -H "Content-Type: application/json" \
  -d '{"question": "Qual o valor do auxílio academia?"}'

curl -s -X DELETE localhost:8000/admin/documents/auxilio-academia \
  -H "Authorization: Bearer tok-rh-estrela"

curl -s localhost:8000/admin/documents -H "Authorization: Bearer tok-rh-estrela"

curl -s localhost:8000/ask -H "Authorization: Bearer tok-carlos" -H "Content-Type: application/json" \
  -d '{"question": "Qual o valor do auxílio academia?"}'

curl -s localhost:8000/ask -H "Authorization: Bearer tok-ana" -H "Content-Type: application/json" \
  -d '{"question": "Como funciona o auxílio academia da empresa?"}'

docker compose exec -T postgres psql -U vereda -d vereda \
  -c "SELECT tenant_id, doc_id, count(*) AS chunks FROM chunks WHERE doc_id = 'auxilio-academia' GROUP BY tenant_id, doc_id;"
```

## O que foi observado

1. Antes da remoção: `{"answer": "O auxílio academia é de R$ 80,00 por mês, pago junto com o salário.", "sources": [{"document_id": "auxilio-academia", "title": "Auxílio academia"}], "origin": "model"}`.
2. `DELETE /admin/documents/auxilio-academia` retornou `200 OK`:
   ```json
   {"doc_id": "auxilio-academia", "reindex": {"indexed": [], "unchanged": ["ferias", "home-office", "plano-saude", "vale-refeicao"]}}
   ```
   E `GET /admin/documents` deixou de listar `auxilio-academia`.
3. Pergunta já feita (Carlos): retornou `R$ 80,00` com `origin: "exact_cache"`.
4. Pergunta nova (Ana, frase nunca feita antes): retornou `R$ 80,00` e citou `auxilio-academia` com `origin: "model"`.
5. Consulta ao Postgres confirmou **2 chunks órfãos** ainda presentes na tabela `chunks`:
   ```
    tenant_id |      doc_id      | chunks
   -----------+------------------+--------
    estrela   | auxilio-academia |      2
   ```

## Causa no código

Há dois derivados que não são limpos quando a base de documentos muda:

1. **Índice vetorial (`chunks`) órfão na remoção:** em `app/assistant/knowledge.py` (`reindex`, linhas 78–103), a função consulta apenas os documentos ainda existentes em `documents` e só faz `DELETE FROM chunks WHERE tenant_id = %s AND doc_id = %s` dentro do loop desses documentos. Os chunks de um documento já removido de `documents` nunca são apagados.
2. **Caches de resposta (`answer_cache` e `semantic_cache`) não invalidados:** em `app/assistant/main.py` (`publish_document`, linhas 104–111; `revoke_document`, linhas 114–122), publicar, atualizar ou remover um documento não invalida os caches da empresa, mantendo respostas obsoletas em `answer_cache` e `semantic_cache`.
