"""Hybrid TF-IDF cosine + token Jaccard + metadata matching engine."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Dict, Iterable, List, Sequence, Set, Tuple

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from backend.models import Item

_STOPWORDS = {
    "a",
    "an",
    "and",
    "at",
    "by",
    "for",
    "from",
    "in",
    "is",
    "it",
    "near",
    "of",
    "on",
    "or",
    "the",
    "to",
    "with",
}

_TOKEN_RE = re.compile(r"[a-z0-9]+")


@dataclass
class MatchEvaluation:
    """Detailed similarity breakdown between a lost and a found item."""

    similarity_score: float
    confidence_pct: float
    tfidf_score: float
    jaccard_score: float
    metadata_bonus: float
    image_hash_bonus: float
    matched_tokens: List[str]
    reason: str


def tokenize(text: str) -> Set[str]:
    """Extract normalized alphanumeric tokens excluding common English stopwords."""
    tokens = _TOKEN_RE.findall(text.lower())
    return {tok for tok in tokens if len(tok) > 1 and tok not in _STOPWORDS}


def build_item_document(item: Item) -> str:
    """Assemble weighted searchable text representation of an item."""
    # Repeating title & tags slightly boosts precision on core object keywords.
    return " ".join(
        part
        for part in [
            item.title,
            item.title,
            item.tags,
            item.tags,
            item.description,
            item.location,
            item.category.replace("_", " "),
        ]
        if part
    )


def compute_jaccard(tokens_a: Set[str], tokens_b: Set[str]) -> Tuple[float, List[str]]:
    """Compute Jaccard similarity and sorted overlapping tokens."""
    if not tokens_a or not tokens_b:
        return 0.0, []
    intersection = tokens_a & tokens_b
    union = tokens_a | tokens_b
    score = len(intersection) / len(union) if union else 0.0
    return score, sorted(intersection)


def compute_metadata_bonus(item_a: Item, item_b: Item, has_text_signal: bool) -> float:
    """Calculate bounded bonus from category match, campus location overlap, and date proximity."""
    bonus = 0.0
    if item_a.category == item_b.category:
        bonus += 0.15

    if item_a.category == item_b.category or has_text_signal:
        loc_tokens_a = tokenize(item_a.location)
        loc_tokens_b = tokenize(item_b.location)
        if item_a.location.strip().lower() == item_b.location.strip().lower():
            bonus += 0.08
        elif loc_tokens_a & loc_tokens_b:
            bonus += 0.05

        try:
            days_apart = abs(
                (
                    date.fromisoformat(item_a.date_occurred)
                    - date.fromisoformat(item_b.date_occurred)
                ).days
            )
            if days_apart <= 1:
                bonus += 0.05
            elif days_apart <= 3:
                bonus += 0.03
            elif days_apart <= 7:
                bonus += 0.015
        except ValueError:
            pass

    return min(bonus, 0.28)


def compute_image_hash_bonus(hash_a: str | None, hash_b: str | None) -> float:
    """Award strong confidence bonus when uploaded or provided image hashes match."""
    if not hash_a or not hash_b:
        return 0.0
    norm_a = hash_a.strip().lower()
    norm_b = hash_b.strip().lower()
    if not norm_a or not norm_b:
        return 0.0
    if norm_a == norm_b:
        return 0.30
    if len(norm_a) >= 8 and len(norm_b) >= 8 and norm_a[:8] == norm_b[:8]:
        return 0.12
    return 0.0


def _compute_tfidf_matrix_scores(
    source_doc: str, candidate_docs: Sequence[str]
) -> List[float]:
    """Compute TF-IDF cosine similarity between source_doc and each candidate_doc."""
    if not candidate_docs:
        return []
    corpus = [source_doc, *candidate_docs]
    try:
        vectorizer = TfidfVectorizer(
            lowercase=True,
            stop_words="english",
            ngram_range=(1, 2),
            token_pattern=r"(?u)\b[a-zA-Z0-9]{2,}\b",
        )
        matrix = vectorizer.fit_transform(corpus)
        sims = cosine_similarity(matrix[0:1], matrix[1:])[0]
        return [float(max(0.0, min(1.0, val))) for val in sims]
    except ValueError:
        return [0.0 for _ in candidate_docs]


def evaluate_pair(
    source_item: Item,
    candidate_item: Item,
    tfidf_score: float,
) -> MatchEvaluation:
    """Combine TF-IDF cosine, token Jaccard, metadata, and image hash into a 0-1 score."""
    tokens_a = tokenize(build_item_document(source_item))
    tokens_b = tokenize(build_item_document(candidate_item))
    jaccard_score, matched_tokens = compute_jaccard(tokens_a, tokens_b)

    base_text = 0.55 * tfidf_score + 0.45 * jaccard_score
    metadata_bonus = compute_metadata_bonus(
        source_item, candidate_item, has_text_signal=base_text >= 0.05
    )
    image_hash_bonus = compute_image_hash_bonus(
        source_item.image_hash, candidate_item.image_hash
    )

    combined = min(1.0, max(0.0, (base_text * 0.72) + metadata_bonus + image_hash_bonus))
    confidence_pct = round(combined * 100.0, 1)

    reasons: List[str] = []
    if source_item.category == candidate_item.category:
        reasons.append(f"same category ({source_item.category.replace('_', ' ')})")
    if matched_tokens:
        reasons.append(f"shared terms: {', '.join(matched_tokens[:5])}")
    if image_hash_bonus >= 0.30:
        reasons.append("exact image hash match")
    elif image_hash_bonus > 0:
        reasons.append("partial image hash match")
    if tokenize(source_item.location) & tokenize(candidate_item.location):
        reasons.append("matching campus location")

    reason_text = "; ".join(reasons) if reasons else "low contextual overlap"

    return MatchEvaluation(
        similarity_score=round(combined, 4),
        confidence_pct=confidence_pct,
        tfidf_score=round(tfidf_score, 4),
        jaccard_score=round(jaccard_score, 4),
        metadata_bonus=round(metadata_bonus, 4),
        image_hash_bonus=round(image_hash_bonus, 4),
        matched_tokens=matched_tokens[:10],
        reason=reason_text,
    )


def find_matches_for_item(
    source_item: Item,
    all_items: Iterable[Item],
    min_score: float = 0.10,
    limit: int = 10,
) -> List[Tuple[Item, MatchEvaluation]]:
    """Rank open opposite-type items (lost <-> found) against source_item."""
    target_type = "found" if source_item.report_type == "lost" else "lost"
    candidates = [
        item
        for item in all_items
        if item.id != source_item.id
        and item.report_type == target_type
        and item.status == "open"
    ]
    if not candidates:
        return []

    source_doc = build_item_document(source_item)
    candidate_docs = [build_item_document(c) for c in candidates]
    tfidf_scores = _compute_tfidf_matrix_scores(source_doc, candidate_docs)

    scored: List[Tuple[Item, MatchEvaluation]] = []
    for candidate, tfidf_val in zip(candidates, tfidf_scores):
        evaluation = evaluate_pair(source_item, candidate, tfidf_val)
        if evaluation.similarity_score >= min_score:
            scored.append((candidate, evaluation))

    scored.sort(key=lambda pair: pair[1].similarity_score, reverse=True)
    return scored[:limit]


def find_global_match_pairs(
    all_items: Sequence[Item],
    min_score: float = 0.20,
    limit: int = 15,
) -> List[Tuple[Item, Item, MatchEvaluation]]:
    """Discover top open Lost <-> Found candidate pairs across the campus catalog."""
    lost_items = [
        item for item in all_items if item.report_type == "lost" and item.status == "open"
    ]
    found_items = [
        item for item in all_items if item.report_type == "found" and item.status == "open"
    ]
    if not lost_items or not found_items:
        return []

    corpus = [build_item_document(item) for item in lost_items + found_items]
    tfidf_lookup: Dict[Tuple[int, int], float] = {}
    try:
        vectorizer = TfidfVectorizer(
            lowercase=True,
            stop_words="english",
            ngram_range=(1, 2),
            token_pattern=r"(?u)\b[a-zA-Z0-9]{2,}\b",
        )
        matrix = vectorizer.fit_transform(corpus)
        n_lost = len(lost_items)
        sim_matrix = cosine_similarity(matrix[:n_lost], matrix[n_lost:])
        for i, lost_item in enumerate(lost_items):
            for j, found_item in enumerate(found_items):
                tfidf_lookup[(lost_item.id, found_item.id)] = float(
                    max(0.0, min(1.0, sim_matrix[i, j]))
                )
    except ValueError:
        pass

    pairs: List[Tuple[Item, Item, MatchEvaluation]] = []
    for lost_item in lost_items:
        for found_item in found_items:
            tfidf_val = tfidf_lookup.get((lost_item.id, found_item.id), 0.0)
            evaluation = evaluate_pair(lost_item, found_item, tfidf_val)
            if evaluation.similarity_score >= min_score:
                pairs.append((lost_item, found_item, evaluation))

    pairs.sort(key=lambda entry: entry[2].similarity_score, reverse=True)
    return pairs[:limit]
