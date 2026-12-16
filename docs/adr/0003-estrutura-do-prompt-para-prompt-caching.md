# 0003. Manter prefixo estático no system prompt e mover data/hora para a mensagem do usuário

- Status: aceita
- Data: 2026-12-14
- Nível: software

## Contexto

No **INC-04**, o custo diário do provider saltou de US$ 1,59 para US$ 5,43 em `2026-08-12`, sem erros nem aumento de volume. O `app/CHANGELOG.md` registra que nessa data a data e a hora atuais passaram a ser inseridas no **início** do `system` prompt (`f"Data e hora atual: {now}\n\n{MANUAL}"`).

O prompt caching do provider opera por match exato de prefixo a partir do primeiro byte, exigindo no mínimo `1.024` tokens em comum com uma chamada dos últimos 5 minutos para cobrar a entrada repetida a 10% do preço. Com um timestamp ISO variável logo no início, `cached_tokens` caiu para `0` em 100% das chamadas.

Restrição não negociável: o modelo deve continuar recebendo a data e a hora atuais em toda chamada (feature de 12/08).

## Opções consideradas

1. Remover a data e a hora atuais do prompt.
2. Mover a data e a hora para o final do `system` prompt (após `MANUAL`).
3. Manter `system_prompt()` 100% estático (apenas `MANUAL`, > 1.024 tokens) e incluir `DATA_HORA_ATUAL: {now}` na mensagem `user`, entre `QUESTION:` e `CONTEXT:`.

## Decisão

Adotar a **opção 3**:

- `system_prompt()` retorna apenas o `MANUAL` estático (5.759 caracteres ≈ 1.440 tokens), garantindo um prefixo imutável acima do limiar de `1.024` tokens em todas as chamadas ao `gpt-fake-large`.
- `build_messages()` inclui `DATA_HORA_ATUAL: {now}` na mensagem `user` entre `QUESTION:` e `CONTEXT:` (região que não interfere no parsing de frases do contexto pelo `provider-fake`, conforme `provider-fake/README.md`).

A opção 1 viola a restrição funcional de 12/08. A opção 3 é preferível à opção 2 por separar claramente instruções estáticas (`system`) de metadados dinâmicos da requisição (`user`), preservando o maior prefixo compartilhado possível entre todas as empresas e perguntas.

## Consequências

- **Positivas:** chamadas seguidas ao modelo passam a reutilizar `cached_tokens >= 1024` (reduzindo em 90% o custo do prefixo e reduzindo a latência proporcional aos tokens não cacheados), mantendo a feature de data/hora ativa.
- **Negativas:** nenhuma mudança de contrato externo; futuras edições em `prompt.py` precisam manter a regra de nunca inserir conteúdo dinâmico antes do `MANUAL`.

## Evidência

- Código: `app/assistant/prompt.py` (`system_prompt`, `build_messages`).
- Incidente coberto: `docs/incidents/INC-04.md`.
- Item da suíte: `inc04-prompt-caching-prefixo` (verifica `cached_tokens >= 1024` em `GET /admin/calls`) + verificação de `DATA_HORA_ATUAL:` no trace em `development`.
