"""TF-IDF + keyword-hybrid retriever over corporate Internal Audit policy clauses."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from app.config import settings
from app.schemas import PolicyCitation


@dataclass(frozen=True)
class PolicyClause:
    """Single parsed clause from the audit policy markdown document."""

    clause_id: str
    title: str
    body: str


class PolicyRetriever:
    """In-memory hybrid TF-IDF retriever over audit compliance clauses."""

    def __init__(self, policy_path: Path | None = None) -> None:
        self.policy_path = policy_path or settings.policy_md_path
        self.clauses = self._parse_clauses(self.policy_path)
        corpus = [f"{c.clause_id} {c.title} {c.body}" for c in self.clauses]
        self._vectorizer = TfidfVectorizer(stop_words="english", ngram_range=(1, 2))
        self._matrix = self._vectorizer.fit_transform(corpus) if corpus else None

    @staticmethod
    def _parse_clauses(path: Path) -> list[PolicyClause]:
        if not path.exists():
            return []
        text = path.read_text(encoding="utf-8")
        pattern = re.compile(r"^###\s+(Clause\s+[\d.]+):\s+(.+)$", re.MULTILINE)
        matches = list(pattern.finditer(text))
        clauses: list[PolicyClause] = []
        for idx, match in enumerate(matches):
            start = match.end()
            end = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
            body_lines = [
                line.strip()
                for line in text[start:end].splitlines()
                if line.strip() and not line.strip().startswith("##")
            ]
            clauses.append(
                PolicyClause(
                    clause_id=match.group(1).strip(),
                    title=match.group(2).strip(),
                    body=" ".join(body_lines),
                )
            )
        return clauses

    def search(self, query: str, top_k: int = 3) -> list[PolicyCitation]:
        """Retrieve top-k policy clauses matching an anomaly or audit question."""
        if not self.clauses or self._matrix is None or not query.strip():
            return []

        q_vec = self._vectorizer.transform([query])
        sims = cosine_similarity(q_vec, self._matrix).flatten()

        query_tokens = set(re.findall(r"[a-z0-9]+", query.lower()))
        scored: list[tuple[float, PolicyClause]] = []
        for idx, clause in enumerate(self.clauses):
            clause_tokens = set(re.findall(r"[a-z0-9]+", f"{clause.title} {clause.body}".lower()))
            overlap = len(query_tokens & clause_tokens) / max(len(query_tokens), 1)
            hybrid_score = 0.75 * float(sims[idx]) + 0.25 * overlap
            scored.append((hybrid_score, clause))

        scored.sort(key=lambda item: item[0], reverse=True)
        results: list[PolicyCitation] = []
        for score, clause in scored[:top_k]:
            if score <= 0.01 and results:
                continue
            results.append(
                PolicyCitation(
                    clause_id=clause.clause_id,
                    title=clause.title,
                    relevance_score=round(min(1.0, score), 3),
                    excerpt=clause.body[:320],
                )
            )
        return results
