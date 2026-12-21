"""Análise local offline (fallback), portada do modo offline do `ia.py`.

Pura e determinística: sem rede, sem I/O e sem IA. Usa um catálogo básico de áreas
para sugerir etapas quando não há ementa e uma sobreposição simples de palavras
entre o objetivo e os tópicos para separar o que focar do que pode esperar.
O `relevance_score` aqui é uma heurística, não um julgamento.
"""

import re
import unicodedata
from dataclasses import dataclass

from tarefa_certa_api.schemas.ai import AiAnalysisOutput

_MAX_ITEMS = 40
_BULLET = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s*")
_TOKEN = re.compile(r"[a-z0-9]{3,}")
_STOPWORDS = frozenset(
    [
        "para",
        "como",
        "com",
        "uma",
        "uns",
        "umas",
        "dos",
        "das",
        "nos",
        "nas",
        "por",
        "que",
        "sobre",
        "entre",
        "mais",
        "menos",
        "curso",
        "aula",
        "modulo",
        "introducao",
        "basico",
        "basica",
        "avancado",
        "avancada",
        "geral",
        "parte",
    ]
)


@dataclass(frozen=True)
class _Area:
    keys: tuple[str, ...]
    name: str
    related: tuple[str, ...]
    stages: tuple[str, ...]


_AREAS: tuple[_Area, ...] = (
    _Area(
        keys=("ciber", "segur", "hack", "pentest", "cyber", "kali"),
        name="Cibersegurança",
        related=(
            "rede",
            "redes",
            "linux",
            "python",
            "seguranca",
            "criptografia",
            "owasp",
            "pentest",
            "firewall",
            "incidente",
            "vulnerabilidade",
            "wireshark",
            "kali",
            "tcp",
            "dns",
            "http",
            "malware",
            "siem",
        ),
        stages=(
            "Fundamentos de redes (TCP/IP, DNS, HTTP)",
            "Linux e linha de comando",
            "Fundamentos de segurança (CIA, ameaças, criptografia)",
            "Python para automação",
            "Laboratório prático (TryHackMe / Hack The Box)",
            "Segurança web (OWASP Top 10)",
            "Certificação de entrada (Security+ ou equivalente)",
        ),
    ),
    _Area(
        keys=("rede", "cisco", "packet", "ccna", "vlan"),
        name="Redes",
        related=(
            "rede",
            "redes",
            "cisco",
            "vlan",
            "ospf",
            "roteamento",
            "switch",
            "tcp",
            "dhcp",
            "nat",
        ),
        stages=(
            "Modelo OSI e TCP/IP",
            "Endereçamento IP e sub-redes",
            "Switching e VLANs",
            "Roteamento (estático, OSPF)",
            "Serviços (DHCP, DNS, NAT, ACL)",
            "Projeto final no Packet Tracer",
        ),
    ),
    _Area(
        keys=("python", "django", "flask", "pandas", "fastapi", "backend", "back-end"),
        name="Programação",
        related=(
            "python",
            "api",
            "backend",
            "banco",
            "sql",
            "testes",
            "git",
            "docker",
            "fastapi",
        ),
        stages=(
            "Sintaxe, variáveis e tipos",
            "Condicionais e laços",
            "Funções e módulos",
            "Listas, dicionários e arquivos",
            "Orientação a objetos",
            "Bibliotecas e APIs",
            "Mini-projeto publicado no GitHub",
        ),
    ),
    _Area(
        keys=("html", "css", "javascript", "react", "front", "landing"),
        name="Desenvolvimento Web",
        related=(
            "html",
            "css",
            "javascript",
            "react",
            "front",
            "web",
            "responsivo",
            "vite",
        ),
        stages=(
            "HTML semântico",
            "CSS, Flexbox e Grid",
            "JavaScript básico e DOM",
            "Consumo de APIs (fetch)",
            "Framework (React) ou projeto avançado",
            "Publicação (GitHub Pages / Vercel)",
        ),
    ),
    _Area(
        keys=("linux", "bash", "terminal", "shell"),
        name="Linux",
        related=(
            "linux",
            "bash",
            "shell",
            "terminal",
            "permissoes",
            "processos",
            "script",
        ),
        stages=(
            "Instalação e estrutura de diretórios",
            "Comandos essenciais",
            "Permissões e usuários",
            "Processos e serviços",
            "Shell script",
        ),
    ),
)

_GENERIC_STAGES: tuple[str, ...] = (
    "Entender o objetivo e o conteúdo do curso",
    "Estudar o conteúdo principal",
    "Praticar com exercícios",
    "Criar um mini-projeto",
    "Revisar e registrar o aprendizado",
)


def _normalize(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).lower()


def _tokens(text: str) -> set[str]:
    return {t for t in _TOKEN.findall(_normalize(text)) if t not in _STOPWORDS}


def _syllabus_items(syllabus: str) -> list[str]:
    seen: set[str] = set()
    items: list[str] = []
    for line in syllabus.splitlines():
        item = _BULLET.sub("", line).strip()
        if 2 <= len(item) <= 200 and item.lower() not in seen:
            seen.add(item.lower())
            items.append(item)
    return items[:_MAX_ITEMS]


def _match_areas(text: str) -> list[_Area]:
    normalized = _normalize(text)
    return [area for area in _AREAS if any(key in normalized for key in area.keys)]


def analyze_locally(
    objective: str, syllabus: str, *, image_ignored: bool = False
) -> AiAnalysisOutput:
    note = (
        " A imagem não é lida no modo local: descreva a ementa em texto para melhorar."
        if image_ignored
        else ""
    )
    items = _syllabus_items(syllabus)
    objective_areas = _match_areas(objective)

    if len(items) < 3:
        areas = objective_areas or _match_areas(f"{objective}\n{syllabus}")
        stages = areas[0].stages if areas else _GENERIC_STAGES
        return AiAnalysisOutput(
            focus_items=list(stages[:6]),
            skip_items=[],
            relevance_score=50,
            summary=(
                "Análise local (sem IA): sem ementa detalhada, sugeri etapas típicas"
                f"{' de ' + areas[0].name if areas else ''}. A relevância é neutra."
                + note
            ),
        )

    keywords = _tokens(objective)
    for area in objective_areas:
        keywords |= set(area.related)

    if not keywords:
        return AiAnalysisOutput(
            focus_items=items[:6],
            skip_items=[],
            relevance_score=50,
            summary="Análise local (sem IA): objetivo sem palavras-chave úteis." + note,
        )

    scored = [
        (index, item, len(_tokens(item) & keywords)) for index, item in enumerate(items)
    ]
    matched = sorted((s for s in scored if s[2] > 0), key=lambda s: (-s[2], s[0]))
    unmatched = [s for s in scored if s[2] == 0]

    if not matched:
        return AiAnalysisOutput(
            focus_items=items[:3],
            skip_items=[],
            relevance_score=0,
            summary=(
                "Análise local (sem IA): nenhum tópico cita palavras do seu objetivo;"
                " mostrei os 3 primeiros para começar." + note
            ),
        )

    return AiAnalysisOutput(
        focus_items=[item for _, item, _ in matched[:8]],
        skip_items=[item for _, item, _ in unmatched[:8]],
        relevance_score=min(100, round(100 * len(matched) / len(items))),
        summary=(
            f"Análise local (sem IA): {len(matched)} de {len(items)} tópicos"
            " têm relação com o objetivo (por palavras em comum)." + note
        ),
    )
