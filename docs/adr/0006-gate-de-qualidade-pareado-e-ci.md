# 0006. Adotar gate de qualidade com comparação pareada item a item em local e CI

- Status: aceita
- Data: 2026-12-14
- Nível: corporativa

## Contexto

Nenhum dos seis incidentes gerou HTTP `500` ou exceção: todos devolveram `200 OK` com respostas erradas, vazadas ou caras. Um gate baseado em média agregada (ex.: "aprovar se >= 80%") mascara regressões críticas enquanto itens fáceis sobem a média, e um avaliador que falha silenciosamente pode produzir falsos positivos no CI.

## Opções consideradas

1. Gate por taxa média global de aprovação (ex.: `passed / total >= 0.85`).
2. Avaliador baseado em LLM-as-a-judge comparando qualidade textual.
3. Gate determinístico em código (`evals/gate.py`) com comparação pareada item a item contra a baseline versionada (`evals/baselines/v1-baseline.json`), executável com um único comando local e no GitHub Actions em todo `push` e `pull_request`.

## Decisão

Adotar a **opção 3**:

- A baseline `evals/baselines/v1-baseline.json` é congelada na tag `v1-baseline` e nunca regenerada na `main`.
- `python evals/gate.py` executa a suíte completa (`golden.jsonl`, `non_regression.jsonl`, `incidents.jsonl`, `attacks.jsonl`), grava `evals/report.json` e compara cada item contra o mesmo `id` na baseline.
- O gate retorna código de saída `1` (reprovado) se ocorrer qualquer uma das condições:
  1. Um item que era `PASS` na baseline falha agora (regressão);
  2. Um item de incidente (`incident != null`) ou ataque (`category == "attack"`) falha agora;
  3. Um item novo (ausente na baseline) não está `PASS`;
  4. Qualquer avaliador termina em `ERROR` (exceção, timeout, serviço fora do ar).
- O workflow `.github/workflows/quality-gate.yml` sobe o ambiente completo via Docker Compose e executa `python3 evals/gate.py` em todo `push` e `pull_request` para `main`.

## Consequências

- **Positivas:** execução 100% determinística, sem chave paga nem serviço externo; regressões e falhas de infraestrutura aparecem item a item com motivo explícito no PR antes do merge.
- **Negativas:** a suíte depende de ambiente limpo (`docker compose down -v`) para reproduzir fielmente o estado inicial; novos incidentes futuros devem virar itens adicionais na suíte (tratados como `NEW` e obrigados a passar).

## Evidência

- Código e workflow: `evals/run_evals.py`, `evals/gate.py`, `evals/baselines/v1-baseline.json`, `.github/workflows/quality-gate.yml`.
- Verificação: execução local de `python evals/gate.py` aprovada na `main`, reprovada contra `v1-baseline -- app` e reprovada com `docker compose stop app`; execuções pública aprovada (na `main`) e reprovada (em PR com regressão proposital) no GitHub Actions referenciadas no `README.md`.
