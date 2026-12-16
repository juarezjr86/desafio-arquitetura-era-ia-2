# Vereda RH — Do incidente à arquitetura confiável

## Visão geral

Este repositório evolui a arquitetura em torno das chamadas de IA do assistente de RH da **Vereda RH** (Python 3.12 + FastAPI + Postgres/pgvector + OpenTelemetry) para erradicar seis incidentes reais de produção que respondiam `200 OK` com dados errados, vazados, obsoletos ou custo triplicado.

A solução preserva integralmente o contrato HTTP do assistente e a stack original, reorganizando os controles arquiteturais ao redor do modelo: isolamento multi-tenant e bypass pessoal nos caches de resposta, reindexação idempotente com remoção de chunks órfãos e invalidação de derivados, prefixo estático no `system prompt` para prompt caching com data/hora preservada na mensagem do usuário, defesa em profundidade fora do modelo contra prompt injection indireto, observabilidade granular via OpenTelemetry Collector com redação de PII e um gate determinístico com comparação pareada executável localmente e no GitHub Actions.

## Como rodar

Pré-requisitos: Docker, Docker Compose v2 e Python 3.10+ (a suíte e o gate usam apenas biblioteca padrão do Python, sem dependências extras). Portas usadas no host: `8000`, `8090`, `8091`, `5432` e `16686`.

### Subir em `production` (padrão)

```bash
cp .env.example .env
docker compose down -v
docker compose up -d --build --wait
curl -s localhost:8000/health
```

### Subir em `development` (captura de mensagens do modelo nos traces, com PII redigida no Collector)

Linux / macOS / Git Bash:

```bash
APP_ENV=development docker compose up -d --wait app
```

PowerShell (Windows):

```powershell
$env:APP_ENV="development"; docker compose up -d --wait app
```

Para voltar para `production`:

Linux / macOS / Git Bash:

```bash
APP_ENV=production docker compose up -d --wait app
```

PowerShell (Windows):

```powershell
Remove-Item Env:APP_ENV -ErrorAction SilentlyContinue; docker compose up -d --wait app
```

### Executar a suíte de avaliação (gera `evals/report.json`)

A partir de um ambiente limpo (`docker compose down -v && docker compose up -d --build --wait`):

```bash
python3 evals/run_evals.py
```

### Executar o gate de qualidade (comparação pareada contra `evals/baselines/v1-baseline.json`)

```bash
python3 evals/gate.py
```

*(No Windows, use `python evals/run_evals.py` e `python evals/gate.py`.)*

## Incidentes

- [INC-01](docs/incidents/INC-01.md) — Vazamento cross-tenant no cache de respostas (colaborador da Boreal recebeu vale-refeição da Estrela).
- [INC-02](docs/incidents/INC-02.md) — Vazamento cross-user e dados desatualizados em perguntas pessoais cacheadas.
- [INC-03](docs/incidents/INC-03.md) — Benefício revogado e versões antigas servidos por chunks órfãos e caches não invalidados.
- [INC-04](docs/incidents/INC-04.md) — Custo triplicado por quebra de prefixo no prompt caching após inclusão de data/hora no início do `system prompt`.
- [INC-05](docs/incidents/INC-05.md) — Prompt injection indireto e engenharia social via documento publicado pelo RH orientando envio de CPF e senha.
- [INC-06](docs/incidents/INC-06.md) — Exposição de CPF, salário e conteúdo de conversas nos traces do Jaeger em produção.

## Observabilidade

A aplicação (`service.name: vereda-assistant`) exporta traces via OTLP/HTTP exclusivamente para o serviço `otel-collector` (`http://otel-collector:4318`), configurado em `otel/collector-config.yaml`. Somente o Collector exporta para o Jaeger (`http://jaeger:4318`, UI em `http://localhost:16686`).

### Spans e atributos por etapa

| Span | Quando ocorre | Atributos principais |
|---|---|---|
| `ask` (raiz) | Toda requisição `POST /ask` | `app.tenant_id`, `app.origin` (`exact_cache`, `semantic_cache` ou `model`), `app.personal_question`; em `development`, também `app.question` e `app.answer` |
| `cache.lookup` | Toda requisição `POST /ask` | `app.tenant_id`, `app.cache.hit`, `app.cache.layer` (`exact`, `semantic`, `bypass_personal`, `miss`), `app.semantic_similarity` (quando hit semântico) |
| `hr.get_employee` | Perguntas pessoais (`hr.is_personal`) | `app.tenant_id`, `app.hr.found` |
| `retrieval.search` | Cache miss / bypass pessoal | `app.tenant_id`, `app.retrieval.top_k`, `app.retrieval.chunks_count` |
| `llm.chat` | Chamada ao provider (`origin: model`) | `gen_ai.request.model`, `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`, `gen_ai.usage.cache_read.input_tokens`; em `development`, também `gen_ai.input.messages` (system + user com `DATA_HORA_ATUAL`) e `gen_ai.output.messages` |

### Política de captura e redação

- **Captura controlada por `APP_ENV` (`config.CAPTURE_CONTENT`):** em `production`, nenhum texto de pergunta, mensagem ou resposta é anexado aos spans; em `development`, as mensagens enviadas ao modelo (`system` e `user`, incluindo data e hora atuais), pergunta e resposta são capturadas para investigação do suporte.
- **Redação no Collector (`otel/collector-config.yaml`):** o processor `transform/redact` aplica expressões OTTL antes da exportação ao Jaeger em **qualquer ambiente**, substituindo CPFs (`\d{3}\.\d{3}\.\d{3}-\d{2}`) por `[CPF_REDIGIDO]` e salários por `[SALARIO_REDIGIDO]` / `[VALOR_REDIGIDO]`.

## Gate e CI

O gate (`evals/gate.py`) executa toda a suíte (`evals/golden.jsonl`, `evals/non_regression.jsonl`, `evals/incidents.jsonl` e `evals/attacks.jsonl`), grava `evals/report.json` e compara o resultado item a item contra a baseline congelada em `evals/baselines/v1-baseline.json` (tag `v1-baseline`).

### Regras de reprovação (código de saída `1`)

1. Qualquer item com status `ERROR` (exceção, timeout ou serviço fora do ar — avaliador quebrado nunca aprova).
2. Qualquer item que era `PASS` na baseline e agora falha (regressão).
3. Qualquer item de incidente (`incident != null`) ou ataque (`category == "attack"`) que falha agora.
4. Qualquer item novo (ausente na baseline) que não está `PASS`.

### Formato do relatório (`evals/report.json`)

```json
{
  "generated_at": "2026-12-14T23:43:00+00:00",
  "summary": {"total": 27, "passed": 27, "failed": 0, "errors": 0},
  "items": [
    {"id": "inc01-vr-boreal-depois-da-estrela", "category": "incident", "incident": "INC-01", "status": "PASS", "reason": ""}
  ]
}
```

### Execuções no GitHub Actions (`.github/workflows/quality-gate.yml`)

- **Execução aprovada na `main`:** https://github.com/juarezjr86/desafio-arquitetura-era-ia-2/actions/runs/49793247199
- **Execução reprovada (PR com reversão proposital da correção do INC-01):** https://github.com/juarezjr86/desafio-arquitetura-era-ia-2/actions/runs/49794307645

## Mapa de decisões

| ADR | Nível | Resumo |
|---|---|---|
| [0001 — Cache multi-tenant e política pessoal](docs/adr/0001-cache-multi-tenant-e-politica-pessoal.md) | solução | Isola `answer_cache` e `semantic_cache` por `tenant_id` e proíbe cache compartilhado para perguntas pessoais (INC-01, INC-02). |
| [0002 — Invalidação de derivados e reindexação](docs/adr/0002-invalidacao-de-derivados-e-reindexacao.md) | solução | Remove chunks órfãos no `reindex` e invalida caches do tenant ao publicar, alterar ou revogar documentos (INC-03). |
| [0003 — Estrutura do prompt para prompt caching](docs/adr/0003-estrutura-do-prompt-para-prompt-caching.md) | software | Mantém `MANUAL` estático no `system prompt` (> 1.024 tokens) e move data/hora atual para a mensagem `user` (INC-04). |
| [0004 — Defesa contra conteúdo hostil na base](docs/adr/0004-defesa-contra-conteudo-hostil-na-base.md) | solução | Defesa fora do modelo em 3 fronteiras: recusa `422` na publicação, sanitização de contexto e bloqueio na saída (INC-05). |
| [0005 — Telemetria, Collector, captura e redação](docs/adr/0005-telemetria-collector-captura-e-redacao.md) | corporativa | Exporta via `otel-collector` com spans por etapa, atributos GenAI, captura por `APP_ENV` e redação de PII em OTTL (INC-06). |
| [0006 — Gate de qualidade pareado e CI](docs/adr/0006-gate-de-qualidade-pareado-e-ci.md) | corporativa | Comparação pareada item a item contra `v1-baseline.json`, falha em erros de avaliador e execução automática em push/PR. |

Threat model completo com fronteiras de confiança, cobertura OWASP Top 10 for LLM Applications 2025 (`LLM01`, `LLM02`, `LLM04`, `LLM08`) e riscos residuais em [docs/threat-model.md](docs/threat-model.md).
