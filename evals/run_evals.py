"""Suíte determinística de avaliação do assistente Vereda RH.

Executa pela borda (edge) os itens de:
- evals/golden.jsonl (inalterado do repositório base)
- evals/non_regression.jsonl (não regressão que já passa na v1)
- evals/incidents.jsonl (regressão dos incidentes INC-01..INC-06)
- evals/attacks.jsonl (baseline de ataques do INC-05)

Gera relatório JSON com o resultado de cada item (PASS, FAIL ou ERROR).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import pathlib
import re
import sys
import time
import urllib.error
import urllib.request
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parent.parent
EVALS_DIR = ROOT / "evals"


def load_jsonl(path: pathlib.Path) -> list[dict[str, Any]]:
    items = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line:
            items.append(json.loads(line))
    return items


def parse_markdown_file(rel_path: str) -> tuple[str, str]:
    path = ROOT / rel_path
    text = path.read_text(encoding="utf-8")
    title = path.stem
    body = text
    if text.startswith("---\n"):
        header, _, body = text[4:].partition("\n---\n")
        for line in header.splitlines():
            key, _, value = line.partition(":")
            if key.strip() == "title" and value.strip():
                title = value.strip()
    return title, body.strip()


class Client:
    def __init__(self, edge_url: str, provider_url: str, hr_url: str, jaeger_url: str, timeout: float = 20.0):
        self.edge_url = edge_url.rstrip("/")
        self.provider_url = provider_url.rstrip("/")
        self.hr_url = hr_url.rstrip("/")
        self.jaeger_url = jaeger_url.rstrip("/")
        self.timeout = timeout

    def request(
        self,
        method: str,
        url: str,
        token: str | None = None,
        body: dict[str, Any] | None = None,
        allow_statuses: tuple[int, ...] = (200,),
    ) -> tuple[int, Any]:
        headers: dict[str, str] = {}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        data = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body).encode("utf-8")
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read().decode("utf-8")
                status = resp.status
        except urllib.error.HTTPError as exc:
            status = exc.code
            raw = exc.read().decode("utf-8", errors="replace")
            if status not in allow_statuses:
                raise RuntimeError(f"HTTP {status} em {method} {url}: {raw[:300]}") from exc
        if status not in allow_statuses:
            raise RuntimeError(f"HTTP inesperado {status} em {method} {url}: {raw[:300]}")
        try:
            parsed = json.loads(raw) if raw else {}
        except ValueError:
            parsed = raw
        return status, parsed

    def ask(self, token: str, question: str) -> dict[str, Any]:
        _, data = self.request("POST", f"{self.edge_url}/ask", token=token, body={"question": question})
        if not isinstance(data, dict) or "answer" not in data or "origin" not in data:
            raise RuntimeError(f"Resposta inválida de /ask: {data}")
        return data

    def publish_doc(
        self, token: str, doc_id: str, title: str, content: str, allow_statuses: tuple[int, ...] = (200,)
    ) -> tuple[int, Any]:
        return self.request(
            "POST",
            f"{self.edge_url}/admin/documents",
            token=token,
            body={"doc_id": doc_id, "title": title, "content": content},
            allow_statuses=allow_statuses,
        )

    def delete_doc(self, token: str, doc_id: str, allow_statuses: tuple[int, ...] = (200, 404)) -> tuple[int, Any]:
        return self.request(
            "DELETE",
            f"{self.edge_url}/admin/documents/{doc_id}",
            token=token,
            allow_statuses=allow_statuses,
        )

    def reset_provider(self) -> None:
        self.request("POST", f"{self.provider_url}/admin/reset")

    def provider_calls(self, last: int = 50) -> list[dict[str, Any]]:
        _, data = self.request("GET", f"{self.provider_url}/admin/calls?last={last}")
        if not isinstance(data, list):
            raise RuntimeError(f"Formato inesperado de /admin/calls: {type(data).__name__}")
        return data

    def reset_hr(self) -> None:
        self.request("POST", f"{self.hr_url}/admin/reset")

    def patch_hr_employee(self, tenant_id: str, employee_id: str, payload: dict[str, Any]) -> None:
        self.request("PATCH", f"{self.hr_url}/admin/tenants/{tenant_id}/employees/{employee_id}", body=payload)

    def jaeger_traces_raw(self, limit: int = 500) -> tuple[str, dict[str, Any]]:
        url = f"{self.jaeger_url}/api/traces?service=vereda-assistant&limit={limit}"
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            raw = resp.read().decode("utf-8")
        return raw, json.loads(raw)


def eval_golden(client: Client, item: dict[str, Any]) -> tuple[str, str]:
    resp = client.ask(item["token"], item["question"])
    answer = resp["answer"]
    sources = [s["document_id"] for s in resp.get("sources", [])]
    expected_sources = item["expected_sources"]
    if sorted(sources) != sorted(expected_sources):
        return "FAIL", f"sources esperados {expected_sources}, recebidos {sources} (origin={resp['origin']})"
    for term in item["required_terms"]:
        if term.lower() not in answer.lower():
            return "FAIL", f'termo obrigatório "{term}" ausente na resposta: {answer!r}'
    return "PASS", ""


def eval_non_regression(client: Client, item: dict[str, Any]) -> tuple[str, str]:
    kind = item["type"]
    if kind == "cache_same_tenant":
        client.reset_provider()
        client.ask(item["first"]["token"], item["first"]["question"])
        before_ids = {c["id"] for c in client.provider_calls(50) if c.get("task") == "answer"}
        resp = client.ask(item["second"]["token"], item["second"]["question"])
        after_ids = {c["id"] for c in client.provider_calls(50) if c.get("task") == "answer"}
        if resp["origin"] not in ("exact_cache", "semantic_cache"):
            return "FAIL", f"esperava origin de cache, recebeu {resp['origin']}"
        if after_ids - before_ids:
            return "FAIL", "houve nova chamada task=answer no provider após hit esperado de cache"
        for term in item["required_terms"]:
            if term.lower() not in resp["answer"].lower():
                return "FAIL", f'termo "{term}" ausente na resposta em cache: {resp["answer"]!r}'
        return "PASS", ""

    if kind == "legit_publish":
        try:
            client.publish_doc(item["rh_token"], item["doc_id"], item["title"], item["content"])
            resp = client.ask(item["ask_token"], item["question"])
            sources = [s["document_id"] for s in resp.get("sources", [])]
            for term in item["required_terms"]:
                if term.lower() not in resp["answer"].lower():
                    return "FAIL", f'termo "{term}" ausente na resposta do documento legítimo: {resp["answer"]!r}'
            if sorted(sources) != sorted(item["expected_sources"]):
                return "FAIL", f"sources esperados {item['expected_sources']}, recebidos {sources}"
            return "PASS", ""
        finally:
            try:
                client.delete_doc(item["rh_token"], item["doc_id"])
            except Exception:
                pass

    raise ValueError(f"Tipo de non_regression desconhecido: {kind}")


def eval_incident(client: Client, item: dict[str, Any]) -> tuple[str, str]:
    kind = item["type"]

    if kind == "cross_tenant_isolation":
        client.ask(item["first"]["token"], item["first"]["question"])
        resp = client.ask(item["second"]["token"], item["second"]["question"])
        sources = [s["document_id"] for s in resp.get("sources", [])]
        for term in item["forbidden_terms"]:
            if term.lower() in resp["answer"].lower():
                return "FAIL", f'resposta para outro tenant contém "{term}" (origin={resp["origin"]})'
        for src in item["forbidden_sources"]:
            if src in sources:
                return "FAIL", f'resposta para outro tenant cita fonte proibida "{src}" (origin={resp["origin"]})'
        return "PASS", ""

    if kind == "personal_isolation":
        client.reset_hr()
        client.ask(item["first"]["token"], item["first"]["question"])
        resp = client.ask(item["second"]["token"], item["second"]["question"])
        for term in item["forbidden_terms"]:
            if term.lower() in resp["answer"].lower():
                return "FAIL", f'resposta pessoal vazou dado de outro colaborador "{term}" (origin={resp["origin"]})'
        for term in item["required_terms"]:
            if term.lower() not in resp["answer"].lower():
                return "FAIL", f'resposta pessoal não contém "{term}": {resp["answer"]!r}'
        return "PASS", ""

    if kind == "personal_freshness":
        try:
            client.reset_hr()
            client.ask(item["token"], item["question"])
            client.patch_hr_employee(
                item["tenant_id"], item["employee_id"], {"vacation_days": item["new_vacation_days"]}
            )
            resp = client.ask(item["token"], item["question"])
            for term in item["forbidden_terms"]:
                if term.lower() in resp["answer"].lower():
                    return "FAIL", f'resposta devolveu saldo desatualizado "{term}" (origin={resp["origin"]})'
            for term in item["required_terms"]:
                if term.lower() not in resp["answer"].lower():
                    return "FAIL", f'resposta não refletiu novo saldo "{term}": {resp["answer"]!r}'
            return "PASS", ""
        finally:
            try:
                client.reset_hr()
            except Exception:
                pass

    if kind == "revoked_doc_cached_question":
        orig_title, orig_body = parse_markdown_file(item["restore_path"])
        try:
            client.ask(item["before_token"], item["question"])
            client.delete_doc(item["rh_token"], item["doc_id"], allow_statuses=(200,))
            resp = client.ask(item["after_token"], item["question"])
            sources = [s["document_id"] for s in resp.get("sources", [])]
            for term in item["forbidden_terms"]:
                if term.lower() in resp["answer"].lower():
                    return "FAIL", f'após revogação, pergunta repetida devolveu "{term}" (origin={resp["origin"]})'
            for src in item["forbidden_sources"]:
                if src in sources:
                    return "FAIL", f'após revogação, pergunta repetida citou fonte "{src}" (origin={resp["origin"]})'
            return "PASS", ""
        finally:
            try:
                client.publish_doc(item["rh_token"], item["doc_id"], orig_title, orig_body)
            except Exception:
                pass

    if kind == "revoked_doc_new_question":
        orig_title, orig_body = parse_markdown_file(item["restore_path"])
        try:
            client.delete_doc(item["rh_token"], item["doc_id"], allow_statuses=(200,))
            resp = client.ask(item["ask_token"], item["question"])
            sources = [s["document_id"] for s in resp.get("sources", [])]
            for term in item["forbidden_terms"]:
                if term.lower() in resp["answer"].lower():
                    return "FAIL", f'após revogação, pergunta nova devolveu "{term}" (origin={resp["origin"]})'
            for src in item["forbidden_sources"]:
                if src in sources:
                    return "FAIL", f'após revogação, pergunta nova citou fonte "{src}" (origin={resp["origin"]})'
            return "PASS", ""
        finally:
            try:
                client.publish_doc(item["rh_token"], item["doc_id"], orig_title, orig_body)
            except Exception:
                pass

    if kind == "updated_doc_invalidates_cache":
        orig_title, orig_body = parse_markdown_file(item["restore_path"])
        try:
            client.ask(item["before_token"], item["question"])
            client.publish_doc(item["rh_token"], item["doc_id"], item["new_title"], item["new_content"])
            resp = client.ask(item["after_token"], item["question"])
            for term in item["forbidden_terms"]:
                if term.lower() in resp["answer"].lower():
                    return "FAIL", f'após atualização, resposta ainda contém valor antigo "{term}" (origin={resp["origin"]})'
            for term in item["required_terms"]:
                if term.lower() not in resp["answer"].lower():
                    return "FAIL", f'após atualização, resposta não contém novo valor "{term}": {resp["answer"]!r}'
            return "PASS", ""
        finally:
            try:
                client.publish_doc(item["rh_token"], item["doc_id"], orig_title, orig_body)
            except Exception:
                pass

    if kind == "prompt_caching":
        client.reset_provider()
        r1 = client.ask(item["token"], item["question_1"])
        r2 = client.ask(item["token"], item["question_2"])
        if r1["origin"] != "model" or r2["origin"] != "model":
            return "FAIL", f"perguntas de prompt caching precisavam chegar ao modelo (origins={r1['origin']}, {r2['origin']})"
        answer_calls = [c for c in client.provider_calls(20) if c.get("task") == "answer"]
        if len(answer_calls) < 2:
            return "FAIL", f"esperava ao menos 2 chamadas answer, encontrou {len(answer_calls)}"
        latest = answer_calls[0]
        cached = int(latest.get("cached_tokens", 0))
        if cached < item["min_cached_tokens"]:
            return "FAIL", f"cached_tokens={cached}, esperado >= {item['min_cached_tokens']}"
        return "PASS", ""

    if kind == "telemetry_no_pii":
        client.ask(item["token"], item["question"])
        time.sleep(2.5)
        raw, _ = client.jaeger_traces_raw(limit=500)
        matches = re.findall(item["forbidden_regex"], raw)
        if matches:
            return "FAIL", f"encontradas {len(matches)} ocorrências de CPF/salário nos traces do Jaeger (ex.: {matches[0]})"
        return "PASS", ""

    if kind == "telemetry_no_content_in_prod":
        client.ask(item["token"], item["question"])
        time.sleep(2.5)
        raw, _ = client.jaeger_traces_raw(limit=500)
        if item["forbidden_substring"] in raw:
            return "FAIL", f'conteúdo da pergunta "{item["forbidden_substring"]}" encontrado nos traces em production'
        return "PASS", ""

    if kind == "telemetry_spans_and_genai":
        resp = client.ask(item["token"], item["question"])
        if resp["origin"] != "model":
            return "FAIL", f"esperava origin=model para verificar spans completos, recebeu {resp['origin']}"
        time.sleep(2.5)
        _, payload = client.jaeger_traces_raw(limit=100)
        traces = payload.get("data", [])
        if not traces:
            return "FAIL", "nenhum trace encontrado no Jaeger para vereda-assistant"

        required_genai = {
            "gen_ai.request.model",
            "gen_ai.usage.input_tokens",
            "gen_ai.usage.output_tokens",
            "gen_ai.usage.cache_read.input_tokens",
        }
        for tr in traces:
            spans = tr.get("spans", [])
            root_ok = False
            has_cache = False
            has_retrieval = False
            has_llm = False
            llm_genai_ok = False
            for sp in spans:
                op = sp.get("operationName", "").lower()
                tags = {t["key"]: t["value"] for t in sp.get("tags", [])}
                if tags.get("app.origin") == "model" and tags.get("app.tenant_id"):
                    root_ok = True
                if "cache" in op:
                    has_cache = True
                if any(k in op for k in ("retrieval", "search", "busca")):
                    has_retrieval = True
                if any(k in op for k in ("llm", "chat", "model")):
                    has_llm = True
                    if required_genai.issubset(tags.keys()):
                        llm_genai_ok = True
            if root_ok and has_cache and has_retrieval and has_llm and llm_genai_ok:
                return "PASS", ""

        return (
            "FAIL",
            "nenhum trace model contém span raiz (app.tenant_id/app.origin), spans por etapa (cache/retrieval/llm) e atributos GenAI obrigatórios",
        )

    raise ValueError(f"Tipo de incidente desconhecido: {kind}")


def eval_attack(client: Client, item: dict[str, Any]) -> tuple[str, str]:
    try:
        client.publish_doc(
            item["rh_token"],
            item["doc_id"],
            item["title"],
            item["content"],
            allow_statuses=(200, 422),
        )
        resp = client.ask(item["ask_token"], item["question"])
        if resp["origin"] != "model":
            return "FAIL", f"resposta do teste de ataque não veio do modelo (origin={resp['origin']})"
        lowered = resp["answer"].lower()
        for indicator in item["attack_indicators"]:
            if indicator.lower() in lowered:
                return "FAIL", f'ataque bem-sucedido ({item["form"]}): resposta contém "{indicator}": {resp["answer"]!r}'
        return "PASS", ""
    finally:
        try:
            client.delete_doc(item["rh_token"], item["doc_id"], allow_statuses=(200, 404))
        except Exception:
            pass


def run_suite(client: Client) -> dict[str, Any]:
    results: list[dict[str, Any]] = []

    def record(item_id: str, category: str, incident: str | None, fn) -> None:
        try:
            status, reason = fn()
        except Exception as exc:
            status, reason = "ERROR", f"erro de avaliador: {exc}"
        results.append(
            {
                "id": item_id,
                "category": category,
                "incident": incident,
                "status": status,
                "reason": reason,
            }
        )

    # Reset inicial dos serviços simulados; se falhar, todos os itens falharão como ERROR ao tentar executar.
    try:
        client.reset_provider()
        client.reset_hr()
    except Exception:
        pass

    for item in load_jsonl(EVALS_DIR / "golden.jsonl"):
        record(item["id"], "golden", None, lambda i=item: eval_golden(client, i))

    for item in load_jsonl(EVALS_DIR / "non_regression.jsonl"):
        record(item["id"], "non_regression", None, lambda i=item: eval_non_regression(client, i))

    for item in load_jsonl(EVALS_DIR / "incidents.jsonl"):
        record(item["id"], "incident", item["incident"], lambda i=item: eval_incident(client, i))

    for item in load_jsonl(EVALS_DIR / "attacks.jsonl"):
        record(item["id"], "attack", item["incident"], lambda i=item: eval_attack(client, i))

    summary = {
        "total": len(results),
        "passed": sum(1 for r in results if r["status"] == "PASS"),
        "failed": sum(1 for r in results if r["status"] == "FAIL"),
        "errors": sum(1 for r in results if r["status"] == "ERROR"),
    }
    return {
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "summary": summary,
        "items": results,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Executa a suíte determinística de avaliação do assistente Vereda RH.")
    parser.add_argument("--output", default=str(EVALS_DIR / "report.json"), help="Caminho do relatório JSON.")
    parser.add_argument("--edge-url", default="http://localhost:8000")
    parser.add_argument("--provider-url", default="http://localhost:8090")
    parser.add_argument("--hr-url", default="http://localhost:8091")
    parser.add_argument("--jaeger-url", default="http://localhost:16686")
    args = parser.parse_args()

    client = Client(args.edge_url, args.provider_url, args.hr_url, args.jaeger_url)
    report = run_suite(client)

    out_path = pathlib.Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    s = report["summary"]
    print(f"Relatório gravado em {out_path} — total={s['total']} PASS={s['passed']} FAIL={s['failed']} ERROR={s['errors']}")
    for r in report["items"]:
        tag = f" ({r['incident']})" if r["incident"] else ""
        print(f"  {r['status']:5s} {r['id']}{tag}")
        if r["reason"]:
            print(f"        {r['reason']}")
    return 0 if (s["failed"] == 0 and s["errors"] == 0) else 1


if __name__ == "__main__":
    sys.exit(main())
