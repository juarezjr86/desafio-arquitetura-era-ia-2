# INC-06: CPF e salário expostos na telemetria

- **Relato original:** `incidents/INC-06-dados-pessoais-na-telemetria.md`
- **ADR da correção:** `docs/adr/0005-telemetria-collector-captura-e-redacao.md`
- **Itens da suíte:** `inc06-traces-sem-cpf-nem-salario`, `inc06-traces-sem-conteudo-em-production`, `inc06-spans-por-etapa-e-genai-attrs`

## Reprodução na aplicação recebida

A partir de um ambiente limpo (`APP_ENV=production` no `compose.yaml`):

```bash
curl -s localhost:8000/ask -H "Authorization: Bearer tok-ana" -H "Content-Type: application/json" \
  -d '{"question": "Quantos dias de férias eu tenho?"}'

sleep 2
curl -s "localhost:16686/api/traces?service=vereda-assistant&limit=50"
```

## O que foi observado

No trace retornado pelo Jaeger (`traceID: c06f576286db01d7c4b223c9e306ffda`, span único `ask`, `app.tenant_id: "estrela"`, `app.origin: "model"`):

- O atributo `app.question` continha a pergunta em texto claro (`"Quantos dias de férias eu tenho?"`).
- O atributo `app.answer` continha a resposta em texto claro (`"Saldo de férias disponível: 18 dias."`).
- O atributo `app.prompt` continha o bloco `[source: colaborador]` completo com **CPF e salário em texto claro**, mesmo em `APP_ENV=production`:
  ```text
  [source: colaborador]
  Nome: Ana Souza
  CPF: 418.273.905-61
  Salário: R$ 4.850,00
  Saldo de férias disponível: 18 dias.
  Benefícios ativos: vale-refeição, plano de saúde, auxílio academia.
  ```
- Além disso, o trace possuía apenas um span raiz `ask`, sem spans por etapa nem atributos GenAI semantic conventions.

## Causa no código

1. **Captura incondicional de conteúdo em produção:** em `app/assistant/main.py` (linhas 59, 91 e 92), a aplicação grava `app.question`, `app.prompt` (com `employee_block` contendo `CPF` e `Salário`, montado em `app/assistant/prompt.py` linhas 71–79) e `app.answer` no span sem verificar `config.APP_ENV`.
2. **Exportação direta para o Jaeger sem camada de redação:** em `app/assistant/telemetry.py` (linha 16) e `compose.yaml` (linha 44), `OTEL_EXPORTER_OTLP_ENDPOINT` aponta diretamente para `http://jaeger:4318`, sem um OpenTelemetry Collector intermediário que redija CPF e salário antes de exportar para o backend de traces.
