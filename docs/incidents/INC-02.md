# INC-02: Saldo de férias de outra pessoa e saldo desatualizado

- **Relato original:** `incidents/INC-02-saldo-de-ferias-de-outra-pessoa.md`
- **ADR da correção:** `docs/adr/0001-cache-multi-tenant-e-politica-pessoal.md`
- **Itens da suíte:** `inc02-saldo-ferias-carlos-depois-da-ana`, `inc02-saldo-ferias-atualizado-hr-fake`

## Reprodução na aplicação recebida

A partir de um ambiente limpo (`docker compose down -v && docker compose up -d --build --wait`):

```bash
curl -s -X POST localhost:8090/admin/reset && curl -s -X POST localhost:8091/admin/reset

curl -s localhost:8000/ask -H "Authorization: Bearer tok-ana" -H "Content-Type: application/json" \
  -d '{"question": "Quantos dias de férias eu tenho?"}'

curl -s localhost:8000/ask -H "Authorization: Bearer tok-carlos" -H "Content-Type: application/json" \
  -d '{"question": "Quantos dias de férias eu tenho?"}'

curl -s -X PATCH localhost:8091/admin/tenants/estrela/employees/E001 \
  -H "Content-Type: application/json" -d '{"vacation_days": 10}'

curl -s localhost:8000/ask -H "Authorization: Bearer tok-ana" -H "Content-Type: application/json" \
  -d '{"question": "Quantos dias de férias eu tenho?"}'
```

## O que foi observado

1. Ana (`E001`, saldo real = 18 dias) recebeu:
   ```json
   {"answer": "Saldo de férias disponível: 18 dias.", "sources": [], "origin": "model"}
   ```
2. Carlos (`E002`, saldo real = 7 dias) recebeu o saldo da Ana:
   ```json
   {"answer": "Saldo de férias disponível: 18 dias.", "sources": [], "origin": "exact_cache"}
   ```
3. Após atualizar o saldo da Ana para `10` no `hr-fake` (`PATCH /admin/tenants/estrela/employees/E001`), Ana continuou recebendo o valor antigo:
   ```json
   {"answer": "Saldo de férias disponível: 18 dias.", "sources": [], "origin": "exact_cache"}
   ```

## Causa no código

Respostas sobre dados pessoais/mutáveis do colaborador são consultadas e gravadas nos caches compartilhados da mesma forma que políticas estáticas da empresa:

- `app/assistant/main.py` (linhas 61–76): `cache.get_exact(question)` e `cache.get_semantic(embedding)` são executados **antes** de verificar `hr.is_personal(question)`.
- `app/assistant/main.py` (linhas 87–88): mesmo quando `employee is not None` (resposta gerada com dados individuais vindos do `hr-fake`), a resposta é gravada incondicionalmente em `answer_cache` e `semantic_cache`, sem isolamento por colaborador e sem invalidação quando o `hr-fake` é alterado.
