"""Knowledge Base search: split by heading, then combine keyword and meaning search."""
import hashlib
import json
import logging
import math
import re
import threading
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from . import config, llm

log = logging.getLogger(__name__)
KB_FILE = config.ROOT / "knowledge" / "alumnx_kb.md"
MAX_CHARS = 1800
STOP = set("a an and are as at be by can do does for from how i in is it me my of on or the to what when "
           "where which who will with you your about tell give please alumnx ai labs".split())

# Words users say -> words the document uses. The document gives program dates without saying "cohort".
SYNONYMS = {"cohort": "accelerator live week program", "batch": "accelerator live week program", "price": "fee",
            "cost": "fee", "salary": "lpa", "founder": "vijender", "ceo": "vijender", "location": "office",
            "located": "office", "testimonial": "success storie", "placement": "referral"}


@dataclass(frozen=True)
class Section:
    id: int
    title: str
    text: str


def words(text: str) -> list[str]:
    tokens = re.findall(r"[a-z0-9]+", text.lower().replace(",", ""))
    # Light stemming so "fees" finds "fee" and "cohorts" finds "cohort".
    return [t[:-1] if len(t) > 3 and t.endswith("s") and not t.endswith("ss") else t for t in tokens if t not in STOP]


def split_sections(markdown: str) -> list[Section]:
    sections, path, lines = [], {}, []

    def close():
        title = " > ".join(path[k] for k in sorted(path))
        part = ""
        for line in lines:
            if part and len(part) + len(line) > MAX_CHARS:
                sections.append(Section(len(sections), title, part.strip()))
                part = ""
            part += line + "\n"
        if part.strip():
            sections.append(Section(len(sections), title, part.strip()))
        lines.clear()

    for line in markdown.splitlines():
        heading = re.match(r"(#+) (.+)", line)
        if heading:
            close()
            level = len(heading[1])
            path = {k: v for k, v in path.items() if k < level}
            path[level] = heading[2]
        elif line.strip():
            lines.append(line)
    close()
    return sections


class KnowledgeBase:
    def __init__(self, path: Path = KB_FILE):
        self.source = path.read_text(encoding="utf-8")
        self.sections = split_sections(self.source)
        self._docs = [Counter(words(s.title + " " + s.title + " " + s.text)) for s in self.sections]
        self._lengths = [sum(d.values()) for d in self._docs]
        self._average = sum(self._lengths) / len(self._lengths)
        self._df = Counter(w for d in self._docs for w in d)
        self._vectors: list[list[float]] | None = None
        self._lock = threading.Lock()

    def keyword_scores(self, query: str) -> dict[int, float]:
        """BM25, the standard keyword ranking formula."""
        scores, n = {}, len(self._docs)
        terms = set(words(query))
        terms |= {w for t in terms for w in words(SYNONYMS.get(t, ""))}
        for i, doc in enumerate(self._docs):
            score = 0.0
            for w in terms:
                if tf := doc.get(w, 0):
                    idf = math.log(1 + (n - self._df[w] + 0.5) / (self._df[w] + 0.5))
                    score += idf * tf * 2.5 / (tf + 1.5 * (0.25 + 0.75 * self._lengths[i] / self._average))
            if score:
                scores[i] = score
        return scores

    def _section_vectors(self, trace: llm.Trace) -> list[list[float]]:
        """Embed the sections once and keep them on disk until the text or model changes."""
        with self._lock:
            if self._vectors is None:
                key = hashlib.sha256((config.MODEL_EMBED + self.source).encode()).hexdigest()[:16]
                cache = config.ROOT / ".cache" / f"kb-{key}.json"
                if cache.exists():
                    self._vectors = json.loads(cache.read_text())
                else:
                    self._vectors = llm.embed(trace, "kb_index", [f"{s.title}\n{s.text}" for s in self.sections], False)
                    cache.parent.mkdir(exist_ok=True)
                    cache.write_text(json.dumps(self._vectors))
            return self._vectors

    def meaning_scores(self, query: str, trace: llm.Trace) -> dict[int, float]:
        def cosine(a, b):
            return sum(x * y for x, y in zip(a, b)) / (math.hypot(*a) * math.hypot(*b) or 1)
        vectors = self._section_vectors(trace)
        q = llm.embed(trace, "kb_search", [query], True)[0]
        return {i: cosine(q, v) for i, v in enumerate(vectors)}

    def search(self, queries: list[str], trace: llm.Trace, k: int = 6) -> list[Section]:
        """Merge both rankings by position (reciprocal rank fusion), so their scales need not match."""
        fused: Counter = Counter()
        for query in queries[:3]:
            rankings = [self.keyword_scores(query)]
            try:
                rankings.append(self.meaning_scores(query, trace))
            except llm.LLMError as e:
                log.warning("Meaning search unavailable, using keywords only: %s", e)
            for scores in rankings:
                for rank, i in enumerate(sorted(scores, key=scores.get, reverse=True)[:12]):
                    fused[i] += 1 / (60 + rank)
        return [self.sections[i] for i, _ in fused.most_common(k)]
