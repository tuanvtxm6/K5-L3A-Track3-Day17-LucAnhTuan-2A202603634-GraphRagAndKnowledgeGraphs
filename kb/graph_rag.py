"""Part 6 — GraphRAG: answer by walking the knowledge graph, not by ranking chunks.

    seeds     entities/symbols named in the question  +  pages BM25 likes best
    expand    breadth-first walk up to `hops`, skipping structural edges and hub nodes
    textualize  typed facts  "head -[REL]-> tail  (source; evidence)"  + best chunk per reached page

Global/community summaries (Edge et al., 2024) are a stretch goal; this is the *local* variant.

    python -m kb.graph_rag "Can I use the 3D view together with map mode?"
    python -m kb.graph_rag --related "map mode"
"""
from __future__ import annotations

import argparse
import json
import re
from collections import deque
from functools import lru_cache

import networkx as nx

from . import config, llm
from .crawl import load_pages
from .flat_rag import generate
from .graph_build import canon, load
from .retriever import get_retriever, tokenize

SKIP_RELATIONS = {"IN_SECTION", "NEXT", "MEMBER_OF"}   # structural: they connect everything to everything
HUB_DEGREE = 40                                        # do not expand *through* nodes busier than this
MAX_FACTS = 40
MAX_PAGES = 6


@lru_cache(maxsize=1)
def graph():
    return load()


def _label(g, n: str) -> str:
    return g.nodes[n].get("label", n)


# --------------------------------------------------------------------------- seeds
def seeds(question: str, g=None, k_pages: int = 3) -> list[str]:
    """Return seed node ids for the question, most specific first, no duplicates:
      1. every Symbol / Entity node whose canonical label occurs in the question
         (match whole words; for single-word labels require length >= 4 to avoid noise),
      2. the pages of the top-`k_pages` BM25 chunks for the question ("page:<slug>").
    """
    g = g or graph()
    by_label: dict[str, list[str]] = {}
    for n, d in g.nodes(data=True):
        if not (n.startswith("sym:") or n.startswith("ent:")):
            continue
        key = canon(d.get("label", n.split(":", 1)[1]))
        if len(key) < 2 or (" " not in key and "." not in key and len(key) < 4):
            continue
        by_label.setdefault(key, []).append(n)

    text = " " + re.sub(r"\s+", " ", question.lower()) + " "
    out: list[str] = []
    for key in sorted(by_label, key=len, reverse=True):          # longest first: "map mode" before "map"
        pat = re.compile(r"(?<![\w.])" + re.escape(key) + r"(?:\(\))?(?![\w])")
        if not pat.search(text):
            continue
        out.extend(n for n in sorted(by_label[key]) if n not in out)
        text = pat.sub(" ", text)                                # shorter labels cannot re-match this span

    for c in get_retriever().search(question, k_pages * 3):
        pid = f"page:{c['slug']}"
        if pid in g and pid not in out:
            out.append(pid)
            k_pages -= 1
            if k_pages <= 0:
                break
    return out


# --------------------------------------------------------------------------- expand
def expand(g, start: list[str], hops: int = 2) -> tuple[set[str], list[tuple]]:
    """Breadth-first walk from the seeds over edges in BOTH directions (g.out_edges and
    g.in_edges), up to `hops` steps. Ignore edges whose relation is in SKIP_RELATIONS.
    A node with total degree > HUB_DEGREE may be reached but is not expanded further
    (seeds are always expanded). Returns (visited nodes, list of traversed edges as
    (u, v, data) tuples, each edge once)."""
    seeds_ = [n for n in dict.fromkeys(start) if n in g]
    visited: set[str] = set(seeds_)
    seed_set = set(seeds_)
    edges: list[tuple] = []
    seen_edges: set[tuple] = set()
    frontier = deque((n, 0) for n in seeds_)
    while frontier:
        n, depth = frontier.popleft()
        if depth >= hops:
            continue
        if n not in seed_set and g.degree(n) > HUB_DEGREE:      # reached, but do not walk through hubs
            continue
        incident = list(g.out_edges(n, keys=True, data=True)) + list(g.in_edges(n, keys=True, data=True))
        for u, v, k, d in incident:
            if d.get("relation") in SKIP_RELATIONS:
                continue
            if (u, v, k) not in seen_edges:
                seen_edges.add((u, v, k))
                edges.append((u, v, d))
            other = v if u == n else u
            if other not in visited:
                visited.add(other)
                frontier.append((other, depth + 1))
    return visited, edges


# --------------------------------------------------------------------------- textualize
def _edge_score(d: dict, question_tokens: set[str], g, u, v) -> float:
    """Prefer semantic (llm) edges and edges whose endpoints share words with the question."""
    words = set(tokenize(_label(g, u) + " " + _label(g, v)))
    return {"llm": 3.0, "derived": 1.0}.get(d.get("layer"), 0.5) + len(words & question_tokens)


def textualize(g, question: str, nodes: set[str], edges: list[tuple]) -> tuple[str, list[str]]:
    """Turn the subgraph into LLM context. Returns (context text, page slugs used).

    * Facts: keep llm-layer and RELATED/LINKS_TO/MENTIONS edges, rank them with _edge_score,
      keep the top MAX_FACTS, one line each:
          Chart.layout -[REQUIRES]-> chart.load   [graph-nexus-api-chart-layout] "evidence..."
      (llm edges carry an evidence quote; other edges just the source slug).
    * Passages: for the reached pages (page:<slug> nodes), rank them by how many kept facts
      cite them, keep MAX_PAGES, and add the best BM25 chunk *from that page* for the question.
      Format passages as "[slug] text" so generate() can cite them.
    """
    keep = {"RELATED", "LINKS_TO", "MENTIONS"}
    qtok = set(tokenize(question))
    candidates = [(u, v, d) for u, v, d in edges if d.get("layer") == "llm" or d.get("relation") in keep]
    candidates.sort(key=lambda e: -_edge_score(e[2], qtok, g, e[0], e[1]))

    facts, seen, cites = [], set(), {}
    for u, v, d in candidates:
        if len(facts) >= MAX_FACTS:
            break
        src = d.get("source", "")
        line = f"{_label(g, u)} -[{d['relation']}]-> {_label(g, v)}"
        if d.get("layer") == "llm":
            line += f"   [{src}] \"{d.get('evidence', '')}\""
            cited = [src]
        else:
            cited = [n.split(":", 1)[1] for n in (u, v) if n.startswith("page:")]
            line += "   [" + ", ".join(cited or [src]) + "]"
        if line in seen:
            continue
        seen.add(line)
        facts.append(line)
        for s in cited:
            if f"page:{s}" in g:
                cites[s] = cites.get(s, 0) + 1

    reached = [n.split(":", 1)[1] for n in nodes if n.startswith("page:")]
    pool = list(dict.fromkeys(list(cites) + sorted(reached)))
    pool.sort(key=lambda s: -cites.get(s, 0))                  # stable: ties keep cited-first order
    retr = get_retriever()
    scores = retr.bm25.scores(tokenize(question))
    by_slug = _chunks_by_slug()
    passages, pages = [], []
    for slug in pool:
        idx = by_slug.get(slug)
        if not idx:
            continue
        best = max(idx, key=lambda i: scores[i])
        passages.append(f"[{slug}] {retr.chunks[best]['text']}")
        pages.append(slug)
        if len(pages) >= MAX_PAGES:
            break

    context = "Graph facts:\n" + ("\n".join(facts) or "(none)")
    if passages:
        context += "\n\nPassages:\n\n" + "\n\n".join(passages)
    return context, pages


@lru_cache(maxsize=1)
def _chunks_by_slug() -> dict[str, list[int]]:
    out: dict[str, list[int]] = {}
    for i, c in enumerate(get_retriever().chunks):
        out.setdefault(c["slug"], []).append(i)
    return out


# --------------------------------------------------------------------------- answer
def answer(question: str, hops: int = 2, hybrid: bool = False) -> dict:
    """GraphRAG answer. hybrid=True also appends the flat-RAG top-4 chunks (graph + text)."""
    g = graph()
    start = seeds(question, g)
    nodes, edges = expand(g, start, hops)
    context, pages = textualize(g, question, nodes, edges)
    if hybrid:
        extra = [c for c in get_retriever().search(question, 4) if c["slug"] not in pages]
        context += "\n\n" + "\n\n".join(f"[{c['slug']}] {c['text']}" for c in extra)
        pages += list(dict.fromkeys(c["slug"] for c in extra))
    return {"answer": generate(question, context), "pages": pages, "seeds": start[:10],
            "subgraph": {"nodes": len(nodes), "edges": len(edges)},
            "context_tokens": llm.approx_tokens(context)}


def related(entity: str, g=None) -> list[str]:
    """Every semantic (llm-layer) edge touching an entity, for exploration in class."""
    g = g or graph()
    key = canon(entity)
    nodes = [n for n, d in g.nodes(data=True) if canon(d.get("label", "")) == key]
    out = []
    for n in nodes:
        for u, v, d in list(g.out_edges(n, data=True)) + list(g.in_edges(n, data=True)):
            if d.get("layer") == "llm":
                out.append(f"{_label(g, u)} -[{d['relation']}]-> {_label(g, v)}  [{d['source']}]")
    return sorted(set(out))


# ------------------------------------------------------- global: community summaries
COMMUNITIES_FILE = config.OUT / "community_summaries.json"

COMMUNITY_SUMMARY_SYSTEM = """You summarize one thematic community of a knowledge graph for the Graph Nexus JavaScript SDK.
Write a dense, factual community report using ONLY the provided graph facts and page excerpts.
Rules:
- Keep every exact API name, option, default, limitation, and enumerated item (do NOT drop items from lists).
- Cite the source page slug in square brackets after each fact, e.g. [graph-nexus-integrations-webgl].
- Start with a short "# <Community Title>" heading, followed by bullet points grouped by sub-topic."""

MAP_SYSTEM = """You are the map step of GraphRAG Global Search over community summaries of the Graph Nexus SDK.
Given a question and ONE community summary, extract only the facts/points relevant to answering the question.
Reply with one JSON object and nothing else:
{"score": <integer 0-100, 0 if irrelevant>, "points": "<concise bullet points with [slug] citations, empty if score=0>"}"""


def _summarize_community(args: tuple[int, set[str], object]) -> dict:
    cid, comm, g = args
    llm_lines, other_lines = [], []
    seen = set()
    for u in comm:
        for _, v, d in g.out_edges(u, data=True):
            if v not in comm or d.get("relation") in SKIP_RELATIONS:
                continue
            src = d.get("source", "")
            line = f"{_label(g, u)} -[{d['relation']}]-> {_label(g, v)}"
            if d.get("layer") == "llm":
                line += f" [{src}] \"{d.get('evidence', '')}\""
                if line not in seen:
                    seen.add(line)
                    llm_lines.append(line)
            else:
                cited = [n.split(":", 1)[1] for n in (u, v) if n.startswith("page:")]
                line += " [" + ", ".join(cited or [src]) + "]"
                if line not in seen:
                    seen.add(line)
                    other_lines.append(line)

    pages_in_comm = sorted(n.split(":", 1)[1] for n in comm if n.startswith("page:"))
    page_map = {p["slug"]: p for p in load_pages()}
    excerpts = []
    for slug in pages_in_comm[:8]:
        p = page_map.get(slug)
        if p:
            excerpts.append(f"[{slug}] {p['title']}\n{p['markdown'][:1200]}")

    facts_block = "\n".join((llm_lines + other_lines)[:80]) or "(none)"
    excerpts_block = "\n\n".join(excerpts)[:7000] or "(none)"
    prompt = (
        f"Community {cid} ({len(comm)} nodes, pages: {', '.join(pages_in_comm) or 'none'}):\n\n"
        f"Graph facts:\n{facts_block}\n\n"
        f"Page excerpts:\n{excerpts_block}"
    )
    summary = llm.chat(prompt, system=COMMUNITY_SUMMARY_SYSTEM, tier="strong", max_tokens=700).strip()
    return {"id": cid, "size": len(comm), "pages": pages_in_comm, "summary": summary}


def build_communities(g=None, min_size: int = 3, seed: int = 42) -> dict:
    """Cluster the knowledge graph via Louvain and summarize each community."""
    g = g or graph()
    ug = nx.Graph()
    for u, v, d in g.edges(data=True):
        if d.get("relation") in SKIP_RELATIONS or u == v:
            continue
        w = 3.0 if d.get("layer") == "llm" else 1.0
        if ug.has_edge(u, v):
            ug[u][v]["weight"] = max(ug[u][v]["weight"], w)
        else:
            ug.add_edge(u, v, weight=w)

    comms = [c for c in nx.community.louvain_communities(ug, weight="weight", seed=seed) if len(c) >= min_size]
    comms.sort(key=len, reverse=True)
    llm.reset_usage()
    print(f"  summarizing {len(comms)} Louvain communities with {config.WORKERS} workers ...")
    summaries = llm.pmap(_summarize_community, [(i, c, g) for i, c in enumerate(comms)])
    COMMUNITIES_FILE.write_text(json.dumps(summaries, indent=1, ensure_ascii=False), encoding="utf-8")
    u = llm.reset_usage()
    stats = {
        "communities": len(summaries),
        "total_nodes_covered": sum(s["size"] for s in summaries),
        "calls": u.calls,
        "input_tokens": u.input_tokens,
        "output_tokens": u.output_tokens,
        "llm_seconds": round(u.seconds, 1),
        "cost_usd": round(u.cost_usd(), 4),
    }
    from .compile_wiki import _save_index_cost
    _save_index_cost("global_communities", stats)
    return stats


def _load_communities() -> list[dict]:
    if not COMMUNITIES_FILE.exists():
        raise SystemExit("out/community_summaries.json missing: run `python -m kb.graph_rag --build-global` first")
    return json.loads(COMMUNITIES_FILE.read_text(encoding="utf-8"))


def _map_community(args: tuple[str, dict]) -> dict:
    question, comm = args
    prompt = f"Question: {question}\n\nCommunity {comm['id']} summary:\n{comm['summary']}"
    raw = llm.chat(prompt, system=MAP_SYSTEM, tier="fast", max_tokens=300)
    data = llm.parse_json(raw, default={})
    if not isinstance(data, dict):
        data = {}
    try:
        score = int(float(data.get("score", 0)))
    except (TypeError, ValueError):
        score = 0
    points = str(data.get("points") or "").strip()
    return {"id": comm["id"], "score": score, "points": points}


def global_answer(question: str, max_context_chars: int = 12000) -> dict:
    """Microsoft GraphRAG-style Global Search: map over Louvain community summaries, then reduce."""
    comms = _load_communities()
    mapped = llm.pmap(_map_community, [(question, c) for c in comms])
    relevant = [m for m in mapped if m["score"] > 0 and m["points"]]
    relevant.sort(key=lambda m: -m["score"])

    parts, used_len = [], 0
    for m in relevant:
        block = f"[Community {m['id']} (relevance {m['score']})]\n{m['points']}"
        if parts and used_len + len(block) > max_context_chars:
            break
        parts.append(block)
        used_len += len(block) + 2

    context = "\n\n".join(parts) or "(no relevant community summaries found)"
    known = {p["slug"] for p in load_pages()}
    cited = [s for s in re.findall(r"\[([a-z0-9][a-z0-9-]*)", context) if s in known]
    return {
        "answer": generate(question, context),
        "pages": list(dict.fromkeys(cited)),
        "communities_matched": len(relevant),
        "context_tokens": llm.approx_tokens(context),
    }


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("question", nargs="*")
    ap.add_argument("--related")
    ap.add_argument("--hybrid", action="store_true")
    ap.add_argument("--build-global", action="store_true", help="build Louvain community summaries")
    ap.add_argument("--global", dest="use_global", action="store_true", help="answer using global community summaries")
    args = ap.parse_args()
    if args.build_global:
        print(json.dumps(build_communities(), indent=2))
    elif args.related:
        print("\n".join(related(args.related)) or "(no semantic edges: did you build with the LLM layer?)")
    elif args.use_global:
        q = " ".join(args.question) or "Which of the centrality measures documented by Nexus take link direction into account, and which one ignores it?"
        out = global_answer(q)
        print(out["answer"], "\n\npages:", ", ".join(out["pages"]))
        print("communities_matched:", out["communities_matched"], "| context_tokens:", out["context_tokens"])
    else:
        q = " ".join(args.question) or "Can I use the 3D view together with map mode?"
        out = answer(q, hybrid=args.hybrid)
        print(out["answer"], "\n\npages:", ", ".join(out["pages"]))
        print("seeds:", out["seeds"], "| subgraph:", out["subgraph"])
