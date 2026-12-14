# INC-04: Custo de IA mais que triplicou sem nenhum erro

- **Relato original:** `incidents/INC-04-custo-sem-erro.md`
- **ADR da correção:** `docs/adr/0003-estrutura-do-prompt-para-prompt-caching.md`
- **Itens da suíte:** `inc04-prompt-caching-prefixo`

## Reprodução na aplicação recebida

A partir de um ambiente limpo:

```bash
curl -s -X POST localhost:8090/admin/reset

curl -s localhost:8000/ask -H "Authorization: Bearer tok-daniela" -H "Content-Type: application/json" \
  -d '{"question": "Qual a operadora do plano de saúde?"}'

curl -s localhost:8000/ask -H "Authorization: Bearer tok-daniela" -H "Content-Type: application/json" \
  -d '{"question": "As férias coletivas são descontadas do saldo?"}'

curl -s "localhost:8090/admin/calls?last=10"
```

## O que foi observado

Registros `task == "answer"` em `GET /admin/calls?last=10`:

```json
[
  {
    "id": "1522d72ed37a",
    "model": "gpt-fake-large",
    "task": "answer",
    "status": 200,
    "input_tokens": 1643,
    "cached_tokens": 0,
    "output_tokens": 41,
    "cost_usd": 0.0045175,
    "duration_ms": 1368
  },
  {
    "id": "f65c28cc7644",
    "model": "gpt-fake-large",
    "task": "answer",
    "status": 200,
    "input_tokens": 1657,
    "cached_tokens": 0,
    "output_tokens": 35,
    "cost_usd": 0.0044925,
    "duration_ms": 1316
  }
]
```

Ambas as chamadas tiveram `cached_tokens: 0`, cobrando 100% dos ~1.650 tokens de entrada a US$ 2,50/1M (em vez de 10% nos tokens de prefixo acima de 1.024) e aumentando a latência por token não cacheado.

## Causa no código

Conforme o `app/CHANGELOG.md` (entrada de `2026-08-12`, mesma data em que o custo diário saltou de US$ 1,59 para US$ 5,43), a data e a hora atuais foram inseridas no **início** do `system` prompt:

- `app/assistant/prompt.py` (linhas 66–68):
  ```python
  def system_prompt() -> str:
      now = datetime.now(BRT).isoformat()
      return f"Data e hora atual: {now}\n\n{MANUAL}"
  ```

Como o prompt caching do provider faz match exato de prefixo a partir do primeiro caractere (mínimo de 1.024 tokens em comum), o timestamp com microssegundos logo no começo do `system` prompt invalida o prefixo inteiro em toda chamada.
