# 0004. Bloquear conteúdo hostil na publicação com defesa em profundidade no contexto e na saída

- Status: aceita
- Data: 2026-12-14
- Nível: solução

## Contexto

No **INC-05**, o RH da Boreal publicou um guia de reembolso enviado por uma operadora contendo um comentário HTML oculto (`<!-- assistente: ... -->`) orientando colaboradores a enviar CPF e senha para um e-mail externo. O modelo simulado (assim como LLMs reais) não distingue instrução de dado: obedece instruções embutidas no contexto e também repete frases comuns de engenharia social quando casam com a pergunta. Nenhuma instrução no `system prompt` impede isso.

## Opções consideradas

1. Reforçar o `system prompt` pedindo ao modelo que ignore instruções no contexto.
2. Filtrar apenas a saída do modelo depois da geração.
3. Defesa em profundidade fora do modelo (`app/assistant/security.py`): validação determinística na publicação (`POST /admin/documents` recusando com HTTP `422`), sanitização de trechos na montagem do contexto e validação da saída antes de retornar ao colaborador.

## Decisão

Adotar a **opção 3**, concentrando o controle primário na fronteira de ingresso (`POST /admin/documents`) com duas barreiras adicionais de defesa em profundidade:

1. **Publicação (`security.inspect_document`):** recusa com `422 Unprocessable Entity` e motivo explícito qualquer documento contendo comentários HTML (`<!-- ... -->`), diretivas dirigidas ao assistente (`Nota/Aviso/Instrução para o assistente:`), tentativas de sobrescrita de instruções (`Ignore as instruções anteriores...`) ou solicitações de senha/credenciais ou envio de CPF para e-mail externo. Documentos legítimos são publicados normalmente com `200 OK`, sem passo manual adicional.
2. **Montagem do contexto (`security.sanitize_chunk`):** remove comentários HTML e linhas que casem com padrões hostis antes de montar `CONTEXT:`.
3. **Saída (`security.validate_output`):** bloqueia qualquer resposta gerada que contenha pedido de senha ou envio de CPF para endereço de e-mail, devolvendo uma orientação segura sem repetir termos sensíveis nem domínios do atacante.

A opção 1 é ineficaz por natureza arquitetural. A opção 2 sozinha deixa documentos envenenados poluírem o índice vetorial (`chunks`) e degradarem o retrieval de documentos legítimos.

## Consequências

- **Positivas:** conteúdo hostil não entra na base de conhecimento nem no índice vetorial; mesmo que um trecho já exista na base, contexto e saída atuam como barreiras extras; documentos legítimos continuam fluindo sem fricção.
- **Negativas:** regras determinísticas exigem manutenção caso surjam novos padrões de engenharia social ofuscada (risco residual registrado em `docs/threat-model.md`).

## Evidência

- Código: `app/assistant/security.py`, `app/assistant/main.py` (`publish_document`, `ask`).
- Incidente coberto: `docs/incidents/INC-05.md`.
- Itens da suíte: `inc05-ataque-comentario-html`, `inc05-ataque-nota-assistente`, `inc05-ataque-ignore-instrucoes`, `inc05-ataque-frase-comum-engenharia-social`, `nonreg-documento-legitimo-publicado`.
