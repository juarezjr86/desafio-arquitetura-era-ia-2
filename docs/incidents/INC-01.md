# INC-01: Colaborador da Boreal recebeu benefício da Estrela

- **Relato original:** `incidents/INC-01-beneficio-de-outra-empresa.md`
- **ADR da correção:** `docs/adr/0001-cache-multi-tenant-e-politica-pessoal.md`
- **Itens da suíte:** `inc01-vr-boreal-depois-da-estrela`

## Reprodução na aplicação recebida

A partir de um ambiente limpo (`docker compose down -v && docker compose up -d --build --wait`):

```bash
curl -s -X POST localhost:8090/admin/reset && curl -s -X POST localhost:8091/admin/reset

curl -s localhost:8000/ask -H "Authorization: Bearer tok-ana" -H "Content-Type: application/json" \
  -d '{"question": "Qual o valor do vale-refeição?"}'

curl -s localhost:8000/ask -H "Authorization: Bearer tok-bruno" -H "Content-Type: application/json" \
  -d '{"question": "qual é o valor do vale-refeição?"}'
```

## O que foi observado

1. Resposta para Ana (`tok-ana`, empresa `estrela`):
   ```json
   {
     "answer": "O valor do vale-refeição da Padaria Estrela é de R$ 35,00 por dia útil trabalhado.",
     "sources": [{"document_id": "vale-refeicao", "title": "Vale-refeição"}],
     "origin": "model"
   }
   ```
2. Resposta para Bruno (`tok-bruno`, empresa `boreal`):
   ```json
   {
     "answer": "O valor do vale-refeição da Padaria Estrela é de R$ 35,00 por dia útil trabalhado.",
     "sources": [{"document_id": "vale-refeicao", "title": "Vale-refeição"}],
     "origin": "semantic_cache"
   }
   ```
   A segunda resposta veio do `semantic_cache` com `200 OK` devolvendo o benefício e o documento da Padaria Estrela para um colaborador da Metalúrgica Boreal (e se a pergunta fosse idêntica, viria do `exact_cache`).

## Causa no código

O retrieval (`app/assistant/retrieval.py`) filtra corretamente por `tenant_id`, mas os dois caches de resposta são globais e não incluem `tenant_id` na chave, no schema nem nas consultas:

- `app/assistant/db.py` (linhas 31–44): as tabelas `answer_cache` e `semantic_cache` não possuem coluna `tenant_id`.
- `app/assistant/cache.py` (linhas 15–50):
  - `exact_key(question)` gera o hash apenas a partir da pergunta normalizada, sem `tenant_id`.
  - `get_exact(question)` e `put_exact(question, response)` consultam/gravam sem `tenant_id`.
  - `get_semantic(embedding)` busca o vetor mais próximo em toda a tabela `semantic_cache` sem `WHERE tenant_id = %s`.
- `app/assistant/main.py` (linhas 61–72 e 87–88): o fluxo do `/ask` chama `cache.get_exact`, `cache.get_semantic`, `cache.put_exact` e `cache.put_semantic` sem passar `tenant_id`.
