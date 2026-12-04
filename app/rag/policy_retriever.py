"""TF-IDF + keyword-hybrid retriever supporting Markdown, TXT, and PDF policy files."""

from __future__ import annotations

from dataclasses import dataclass
import io
from pathlib import Path
import re

from pypdf import PdfReader
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from app.config import settings
from app.schemas import PolicyCitation


@dataclass(frozen=True)
class PolicyClause:
    """Single parsed clause or chunk from a corporate audit policy document."""

    clause_id: str
    title: str
    body: str


class PolicyRetriever:
    """In-memory hybrid TF-IDF retriever over audit compliance clauses."""

    def __init__(self, policy_path: Path | None = None, raw_text: str | None = None) -> None:
        self.policy_path = policy_path or settings.policy_md_path
        text = raw_text if raw_text is not None else (
            self.policy_path.read_text(encoding="utf-8") if self.policy_path.exists() else ""
        )
        self.clauses = self._parse_clauses(text)
        corpus = [f"{c.clause_id} {c.title} {c.body}" for c in self.clauses]
        self._vectorizer = TfidfVectorizer(stop_words="english", ngram_range=(1, 2))
        self._matrix = self._vectorizer.fit_transform(corpus) if corpus else None

    @staticmethod
    def _parse_clauses(text: str) -> list[PolicyClause]:
        if not text.strip():
            return []
        pattern = re.compile(r"^###\s+(Clause\s+[\d.]+):\s+(.+)$", re.MULTILINE)
        matches = list(pattern.finditer(text))
        if matches:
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

        # Generic fallback chunking for custom uploaded policies without ### Clause headers
        paragraphs = [p.strip() for p in re.split(r"\n\s*\n+", text) if len(p.strip()) >= 25]
        if not paragraphs:
            paragraphs = [text.strip()]
        chunks: list[PolicyClause] = []
        for idx, para in enumerate(paragraphs, start=1):
            clean = " ".join(para.splitlines()).strip()
            first_sentence = clean.split(".")[0][:64].strip() or f"Policy Section {idx}"
            chunks.append(
                PolicyClause(
                    clause_id=f"Section {idx}",
                    title=first_sentence,
                    body=clean,
                )
            )
        return chunks

    def list_clauses(self) -> list[PolicyCitation]:
        """Return all indexed policy clauses."""
        return [
            PolicyCitation(
                clause_id=c.clause_id,
                title=c.title,
                relevance_score=1.0,
                excerpt=c.body[:320],
            )
            for c in self.clauses
        ]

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


_ACTIVE_RETRIEVER: PolicyRetriever | None = None


def extract_policy_text(filename: str, raw_bytes: bytes) -> str:
    """Extract UTF-8 text from an uploaded PDF, Markdown, or plain text policy file."""
    lower = filename.lower()
    if lower.endswith(".pdf"):
        reader = PdfReader(io.BytesIO(raw_bytes))
        pages = [page.extract_text() or "" for page in reader.pages]
        text = "\n\n".join(p.strip() for p in pages if p.strip())
        if not text.strip():
            raise ValueError("Uploaded PDF contains no extractable text.")
        return text
    return raw_bytes.decode("utf-8")


def get_active_retriever(policy_path: Path | None = None) -> PolicyRetriever:
    """Return active PolicyRetriever singleton (or custom path retriever)."""
    global _ACTIVE_RETRIEVER
    if policy_path is not None:
        return PolicyRetriever(policy_path=policy_path)
    if _ACTIVE_RETRIEVER is None:
        _ACTIVE_RETRIEVER = PolicyRetriever()
    return _ACTIVE_RETRIEVER


def update_active_policy(filename: str, raw_bytes: bytes) -> PolicyRetriever:
    """Parse uploaded policy bytes and replace the active retriever in memory."""
    global _ACTIVE_RETRIEVER
    text = extract_policy_text(filename, raw_bytes)
    retriever = PolicyRetriever(raw_text=text)
    if not retriever.clauses:
        raise ValueError("No valid policy clauses or sections found in uploaded file.")
    _ACTIVE_RETRIEVER = retriever
    return retriever


def reset_active_policy() -> PolicyRetriever:
    """Restore the default built-in corporate audit policy."""
    global _ACTIVE_RETRIEVER
    _ACTIVE_RETRIEVER = PolicyRetriever()
    return _ACTIVE_RETRIEVER
