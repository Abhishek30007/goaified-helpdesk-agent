"""Hybrid BM25 + TF-IDF cosine RAG engine for internal HR and IT policies."""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from backend.app.logging_config import get_logger, log_event

logger = get_logger("goaified.rag")

STOPWORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "can",
        "do",
        "does",
        "for",
        "from",
        "how",
        "i",
        "if",
        "in",
        "is",
        "it",
        "many",
        "may",
        "must",
        "my",
        "of",
        "on",
        "or",
        "per",
        "required",
        "should",
        "that",
        "the",
        "their",
        "this",
        "to",
        "up",
        "what",
        "when",
        "where",
        "which",
        "who",
        "with",
    }
)


def _slugify(title: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", title.strip().lower()).strip("-")
    return slug or "overview"


def _normalize_token(token: str) -> str:
    if len(token) > 4 and token.endswith("ies"):
        return token[:-3] + "y"
    if len(token) > 4 and token.endswith("s") and not token.endswith("ss"):
        return token[:-1]
    return token


def tokenize(text: str) -> list[str]:
    """Tokenize text into normalized, stopword-filtered terms."""
    raw_tokens = re.findall(r"[a-z0-9]+", text.lower())
    return [_normalize_token(t) for t in raw_tokens if t not in STOPWORDS]


@dataclass(frozen=True)
class PolicyChunk:
    """Single Markdown section extracted from a policy document."""

    filename: str
    section_slug: str
    section_title: str
    doc_title: str
    content: str

    @property
    def source_ref(self) -> str:
        return f"{self.filename}#{self.section_slug}"


@dataclass(frozen=True)
class RetrievedChunk:
    """Policy chunk paired with hybrid retrieval score."""

    chunk: PolicyChunk
    score: float


@dataclass(frozen=True)
class PolicyAnswer:
    """Grounded RAG response with exact section-level citations."""

    grounded: bool
    answer: str
    citations: list[str]
    retrieved: list[RetrievedChunk]


class PolicyRAGEngine:
    """Section-level Markdown retriever combining BM25 and TF-IDF cosine similarity."""

    def __init__(self, policies_dir: Path | str | None = None) -> None:
        default_dir = Path(__file__).resolve().parents[2] / "data" / "policies"
        self.policies_dir = Path(policies_dir) if policies_dir else default_dir
        self.chunks: list[PolicyChunk] = []
        self._doc_tokens: list[list[str]] = []
        self._doc_tf: list[Counter[str]] = []
        self._df: Counter[str] = Counter()
        self._idf: dict[str, float] = {}
        self._tfidf_norms: list[float] = []
        self._avg_dl: float = 0.0
        self._load_and_index()

    def _load_and_index(self) -> None:
        if not self.policies_dir.exists():
            log_event(logger, "rag.policies_dir.missing", path=str(self.policies_dir))
            return

        for md_path in sorted(self.policies_dir.glob("*.md")):
            text = md_path.read_text(encoding="utf-8")
            self.chunks.extend(self._parse_markdown(md_path.name, text))

        if not self.chunks:
            return

        for chunk in self.chunks:
            # Weight section title twice so heading matches surface strongly.
            tokens = tokenize(f"{chunk.section_title} {chunk.section_title} {chunk.content}")
            self._doc_tokens.append(tokens)
            tf = Counter(tokens)
            self._doc_tf.append(tf)
            for term in tf:
                self._df[term] += 1

        n_docs = len(self.chunks)
        self._avg_dl = sum(len(toks) for toks in self._doc_tokens) / max(n_docs, 1)

        for term, df in self._df.items():
            # Smooth IDF compatible with both BM25 and TF-IDF cosine.
            self._idf[term] = math.log(1.0 + (n_docs - df + 0.5) / (df + 0.5))

        for tf in self._doc_tf:
            norm_sq = sum(((1.0 + math.log(freq)) * self._idf.get(term, 0.0)) ** 2 for term, freq in tf.items())
            self._tfidf_norms.append(math.sqrt(norm_sq) or 1.0)

        log_event(logger, "rag.index.built", chunkCount=n_docs)

    @staticmethod
    def _parse_markdown(filename: str, text: str) -> list[PolicyChunk]:
        doc_title = filename
        sections: list[PolicyChunk] = []
        current_title: str | None = None
        buffer: list[str] = []

        for line in text.splitlines():
            if line.startswith("# "):
                doc_title = line[2:].strip()
            elif line.startswith("## "):
                if current_title is not None and any(ln.strip() for ln in buffer):
                    sections.append(
                        PolicyChunk(
                            filename=filename,
                            section_slug=_slugify(current_title),
                            section_title=current_title,
                            doc_title=doc_title,
                            content="\n".join(buffer).strip(),
                        )
                    )
                current_title = line[3:].strip()
                buffer = []
            else:
                buffer.append(line)

        if current_title is not None and any(ln.strip() for ln in buffer):
            sections.append(
                PolicyChunk(
                    filename=filename,
                    section_slug=_slugify(current_title),
                    section_title=current_title,
                    doc_title=doc_title,
                    content="\n".join(buffer).strip(),
                )
            )
        return sections

    def retrieve(self, query: str, top_k: int = 3, min_score: float = 0.20) -> list[RetrievedChunk]:
        """Return top-k policy chunks exceeding the hybrid relevance threshold."""
        if not self.chunks:
            return []

        q_tokens = tokenize(query)
        if not q_tokens:
            return []

        q_tf = Counter(q_tokens)
        q_weights: dict[str, float] = {
            term: (1.0 + math.log(freq)) * self._idf.get(term, 0.0)
            for term, freq in q_tf.items()
            if term in self._idf
        }
        if not q_weights:
            return []

        q_norm = math.sqrt(sum(w * w for w in q_weights.values())) or 1.0
        k1 = 1.5
        b = 0.75

        scored: list[tuple[int, float, float]] = []
        for idx, doc_tf in enumerate(self._doc_tf):
            dl = len(self._doc_tokens[idx]) or 1
            bm25 = 0.0
            dot = 0.0
            matched_terms = 0

            for term in q_tf:
                if term not in doc_tf:
                    continue
                matched_terms += 1
                freq = doc_tf[term]
                idf = self._idf.get(term, 0.0)
                bm25 += idf * (freq * (k1 + 1.0)) / (freq + k1 * (1.0 - b + b * dl / self._avg_dl))
                d_weight = (1.0 + math.log(freq)) * idf
                dot += q_weights.get(term, 0.0) * d_weight

            if matched_terms == 0:
                continue

            cosine = dot / (q_norm * self._tfidf_norms[idx])
            coverage = matched_terms / len(q_tf)
            scored.append((idx, bm25, cosine * 0.65 + coverage * 0.35))

        if not scored:
            return []

        max_bm25 = max(item[1] for item in scored) or 1.0
        ranked: list[RetrievedChunk] = []
        for idx, bm25, sim in scored:
            hybrid = 0.55 * (bm25 / max_bm25) * sim + 0.45 * sim
            if hybrid >= min_score:
                ranked.append(RetrievedChunk(chunk=self.chunks[idx], score=round(hybrid, 4)))

        ranked.sort(key=lambda item: item.score, reverse=True)
        return ranked[:top_k]

    def answer_policy_query(self, query: str, top_k: int = 2) -> PolicyAnswer:
        """Return a grounded policy summary with exact [Source: filename#section] citations."""
        hits = self.retrieve(query=query, top_k=top_k)
        if not hits:
            log_event(logger, "rag.query.abstain", hits=0)
            return PolicyAnswer(
                grounded=False,
                answer=(
                    "I could not find a matching HR or IT policy section for that question. "
                    "Please rephrase with the policy topic (leave, WFH/expenses, VPN, or infosec)."
                ),
                citations=[],
                retrieved=[],
            )

        citations = [hit.chunk.source_ref for hit in hits]
        lines = [
            f"Based on GoAified internal policy [Source: {hits[0].chunk.source_ref}]:",
            hits[0].chunk.content,
        ]
        if len(hits) > 1 and hits[1].score >= hits[0].score * 0.72:
            lines.append("")
            lines.append(
                f"Related guidance [Source: {hits[1].chunk.source_ref}]: {hits[1].chunk.content}"
            )

        log_event(logger, "rag.query.grounded", citations=citations, topScore=hits[0].score)
        return PolicyAnswer(
            grounded=True,
            answer="\n".join(lines),
            citations=citations,
            retrieved=hits,
        )
