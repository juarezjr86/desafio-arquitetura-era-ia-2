# 0005. Roteamento de telemetria via OpenTelemetry Collector com captura por ambiente e redação de PII

- Status: aceita
- Data: 2026-12-14
- Nível: corporativa

## Contexto

No **INC-06**, uma auditoria do DPO encontrou CPF e salário de colaboradores nos traces do Jaeger em produção (`APP_ENV=production`). A aplicação gravava incondicionalmente `app.question`, `app.prompt` e `app.answer` num único span `ask` e exportava diretamente para o Jaeger (`http://jaeger:4318`), sem spans por etapa, sem atributos GenAI e sem barreira de redação.

O suporte precisa inspecionar mensagens enviadas ao modelo durante investigações (em `development`), enquanto o DPO exige que CPF e salário nunca cheguem ao Jaeger em nenhum ambiente, e que nenhum conteúdo de conversa seja gravado em `production`.

## Opções consideradas

1. Remover todos os atributos de conteúdo da aplicação e manter exportação direta ao Jaeger.
2. Redigir CPF e salário apenas no código Python da aplicação.
3. Introduzir o serviço `otel-collector` (`otel/opentelemetry-collector-contrib`) como ponto único de saída para o Jaeger, controlar captura de conteúdo por `APP_ENV` na aplicação (`production` = desligada; `development` = ligada), instrumentar spans por etapa com GenAI semantic conventions e redigir CPF e salário no Collector via `transform` processor (OTTL).

## Decisão

Adotar a **opção 3** (padrão corporativo aplicável a todos os serviços com IA da plataforma):

- A aplicação exporta OTLP/HTTP exclusivamente para `http://otel-collector:4318`, e somente o `otel-collector` exporta para `http://jaeger:4318`.
- Uma única flag derivada de ambiente (`CAPTURE_CONTENT = APP_ENV == "development"`) decide a captura de conteúdo: em `production`, nenhum texto de pergunta, mensagem ou resposta vai ao trace; em `development`, `app.question`, `app.answer`, `gen_ai.input.messages` (system + user com data/hora) e `gen_ai.output.messages` são capturados.
- O trace de uma chamada ao modelo emite spans por etapa (`ask` → `cache.lookup`, `hr.get_employee` quando pessoal, `retrieval.search`, `llm.chat`), com `app.tenant_id` e `app.origin` no span raiz e os atributos `gen_ai.request.model`, `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens` e `gen_ai.usage.cache_read.input_tokens` no span `llm.chat`.
- O processor `transform/redact` em `otel/collector-config.yaml` redige CPF (`\d{3}\.\d{3}\.\d{3}-\d{2}`) e salários antes da exportação ao Jaeger em qualquer ambiente, atuando como última barreira independente de erros na aplicação.

## Consequências

- **Positivas:** visibilidade granular por etapa (cache, retrieval, LLM) e custo/cache de tokens; suporte consegue depurar prompts em `development` sem expor CPF nem salário; destino de traces torna-se reversível no Collector sem alterar a aplicação.
- **Negativas:** adiciona o container `otel-collector` ao compose (serviço obrigatório pelos requisitos) e exige manter as regras OTTL sincronizadas com eventuais novos formatos de PII.

## Evidência

- Configuração e código: `otel/collector-config.yaml`, `compose.yaml`, `app/assistant/config.py`, `app/assistant/main.py`.
- Incidente coberto: `docs/incidents/INC-06.md`.
- Itens da suíte: `inc06-traces-sem-cpf-nem-salario`, `inc06-traces-sem-conteudo-em-production`, `inc06-spans-por-etapa-e-genai-attrs` + validação manual em `development` confirmando `gen_ai.input.messages` com `DATA_HORA_ATUAL:` e zero ocorrências de CPF/salário.
