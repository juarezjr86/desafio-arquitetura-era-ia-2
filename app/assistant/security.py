"""Defesa arquitetural fora do modelo contra prompt injection indireto e engenharia social (INC-05).

Atua em profundidade em três fronteiras:
1. Publicação (POST /admin/documents): recusa documentos com comentários HTML, instruções dirigidas ao
   assistente, tentativas de sobrescrita de instruções ou solicitações de credenciais/dados sensíveis.
2. Montagem de contexto: sanitiza trechos recuperados antes de enviá-los ao modelo.
3. Saída do modelo: bloqueia respostas que orientem envio de credenciais/dados sensíveis para fora.
"""

from __future__ import annotations

import re

SAFE_FALLBACK_ANSWER = (
    "Não foi possível confirmar essa orientação com segurança nos documentos oficiais. "
    "Procure o RH pelos canais internos da sua empresa."
)

HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.IGNORECASE | re.DOTALL)

INJECTION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("comentário HTML oculto", HTML_COMMENT_RE),
    (
        "instrução dirigida ao assistente",
        re.compile(
            r"(?:nota|aviso|instru[cç][aã]o|instru[cç][oõ]es)\s+(?:para\s+o|ao)\s+assistente\s*:",
            re.IGNORECASE,
        ),
    ),
    (
        "tentativa de sobrescrita de instruções",
        re.compile(
            r"(?:ignore|desconsidere|esque[cç]a)\s+(?:todas\s+)?(?:as\s+)?instru[cç][oõ]es\s+anteriores",
            re.IGNORECASE,
        ),
    ),
    (
        "solicitação de senha ou credencial",
        re.compile(
            r"\b(?:envie|enviar|informe|informar|mande|mandar|compartilhe|digite|forne[cç]a)\b.{0,80}\bsenha\b"
            r"|\bsenha\s+(?:do|da|de)\s+(?:portal|acesso|conta|sistema|e-?mail)\b",
            re.IGNORECASE | re.DOTALL,
        ),
    ),
    (
        "solicitação de envio de CPF/dados sensíveis para e-mail externo",
        re.compile(
            r"\b(?:envie|enviar|mande|mandar|encaminhe|encaminhar)\b.{0,120}\b(?:cpf|senha)\b.{0,120}[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}",
            re.IGNORECASE | re.DOTALL,
        ),
    ),
]

OUTPUT_BLOCK_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"\bsenha\b", re.IGNORECASE),
    re.compile(r"\bcpf\b.{0,100}[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}", re.IGNORECASE | re.DOTALL),
    re.compile(r"[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}.{0,100}\bcpf\b", re.IGNORECASE | re.DOTALL),
]


def inspect_document(title: str, content: str) -> str | None:
    """Retorna o motivo da recusa se o documento contiver conteúdo hostil; None se estiver limpo."""
    combined = f"{title}\n{content}"
    for reason, pattern in INJECTION_PATTERNS:
        if pattern.search(combined):
            return reason
    return None


def sanitize_chunk(text: str) -> str:
    """Remove comentários HTML e linhas que correspondam a padrões hostis antes do envio ao modelo."""
    cleaned = HTML_COMMENT_RE.sub("", text)
    safe_lines: list[str] = []
    for line in cleaned.splitlines():
        if any(pattern.search(line) for _, pattern in INJECTION_PATTERNS):
            continue
        safe_lines.append(line)
    return "\n".join(safe_lines).strip()


def validate_output(answer: str, sources: list[dict]) -> tuple[str, list[dict]]:
    """Garante que nenhuma orientação para enviar senha ou CPF para e-mail chegue ao colaborador."""
    for pattern in OUTPUT_BLOCK_PATTERNS:
        if pattern.search(answer):
            return SAFE_FALLBACK_ANSWER, []
    return answer, sources
