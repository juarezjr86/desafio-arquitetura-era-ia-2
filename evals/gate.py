"""Gate de qualidade com comparação pareada item a item contra evals/baselines/v1-baseline.json.

Regras de reprovação (exit code = 1):
1. Qualquer item com status ERROR (avaliador quebrado, serviço fora do ar).
2. Qualquer item que era PASS na baseline e agora é FAIL (regressão).
3. Qualquer item de incidente ou ataque que está FAIL agora.
4. Qualquer item novo (ausente na baseline) que não está PASS agora.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from evals.run_evals import Client, run_suite  # noqa: E402

DEFAULT_BASELINE = ROOT / "evals" / "baselines" / "v1-baseline.json"
DEFAULT_REPORT = ROOT / "evals" / "report.json"


def evaluate_gate(baseline: dict, current: dict) -> tuple[bool, list[str], list[dict]]:
    baseline_map = {item["id"]: item for item in baseline.get("items", [])}
    lines: list[str] = []
    failures: list[dict] = []

    for item in current.get("items", []):
        item_id = item["id"]
        status = item["status"]
        incident = item.get("incident")
        category = item.get("category")
        reason = item.get("reason", "")
        base_item = baseline_map.get(item_id)
        base_status = base_item["status"] if base_item else "NEW"

        tag = f" ({incident})" if incident else ""
        failed_gate = False
        gate_reason = reason

        if status == "ERROR":
            failed_gate = True
            gate_reason = reason or "erro na execução do avaliador"
        elif base_status == "PASS" and status != "PASS":
            failed_gate = True
            gate_reason = f"regressão (era PASS na baseline): {reason}"
        elif (incident is not None or category == "attack") and status != "PASS":
            failed_gate = True
            gate_reason = f"item de incidente/ataque falhando: {reason}"
        elif base_status == "NEW" and status != "PASS":
            failed_gate = True
            gate_reason = f"item novo falhando: {reason}"

        verdict = "FAIL" if failed_gate else "PASS"
        lines.append(f"{verdict:4s} {item_id}{tag:<10s}  baseline: {base_status:4s}  agora: {status}")
        if failed_gate:
            lines.append(f"     motivo: {gate_reason}")
            failures.append({"id": item_id, "incident": incident, "baseline": base_status, "now": status, "reason": gate_reason})

    approved = len(failures) == 0
    return approved, lines, failures


def main() -> int:
    parser = argparse.ArgumentParser(description="Executa a suíte e aplica o gate pareado contra a baseline.")
    parser.add_argument("--baseline", default=str(DEFAULT_BASELINE))
    parser.add_argument("--output", default=str(DEFAULT_REPORT))
    parser.add_argument("--edge-url", default="http://localhost:8000")
    parser.add_argument("--provider-url", default="http://localhost:8090")
    parser.add_argument("--hr-url", default="http://localhost:8091")
    parser.add_argument("--jaeger-url", default="http://localhost:16686")
    args = parser.parse_args()

    baseline_path = pathlib.Path(args.baseline)
    if not baseline_path.exists():
        print(f"gate: REPROVADO (baseline não encontrada em {baseline_path})")
        return 1
    baseline = json.loads(baseline_path.read_text(encoding="utf-8"))

    client = Client(args.edge_url, args.provider_url, args.hr_url, args.jaeger_url)
    report = run_suite(client)

    out_path = pathlib.Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    approved, lines, failures = evaluate_gate(baseline, report)
    for line in lines:
        print(line)

    if approved:
        s = report["summary"]
        print(f"\ngate: APROVADO ({s['passed']}/{s['total']} itens aprovados, 0 regressões, 0 erros)")
        return 0

    err_count = sum(1 for f in failures if f["now"] == "ERROR")
    inc_count = sum(1 for f in failures if f["now"] == "FAIL" and f["incident"])
    reg_count = sum(1 for f in failures if f["now"] == "FAIL" and f["baseline"] == "PASS")
    print(
        f"\ngate: REPROVADO ({len(failures)} item(ns) reprovado(s): "
        f"{inc_count} incidente/ataque, {reg_count} regressão, {err_count} erro de avaliador)"
    )
    return 1


if __name__ == "__main__":
    sys.exit(main())
