import re
from threading import RLock

import jieba
from rank_bm25 import BM25Okapi


def tokenize(text):
    return [word for word in jieba.lcut(text.lower()) if re.search(r"[\w\u4e00-\u9fff]", word)]


def is_internal(entry):
    return any(key.startswith("密级") and "内部" in value for key, value in entry["fields"].items())


class HybridRetriever:
    def __init__(self, repository, vectors, embedding, settings, reranker=None):
        self.reranker = reranker
        self.repo, self.vectors, self.embedding, self.settings = (
            repository,
            vectors,
            embedding,
            settings,
        )
        self._signature = None
        self.entries, self.bm25 = [], None
        self.lock = RLock()

    def refresh(self):
        active = self.repo.active()
        signature = tuple(sorted(source["active_revision"] for source in active))
        if signature != self._signature:
            entries = self.repo.parents(signature)
            self.entries = entries
            self.bm25 = (
                BM25Okapi([tokenize(e["sheet"] + " " + e["text"]) for e in entries])
                if entries
                else None
            )
            self._signature = signature
        return signature

    def search(
        self,
        query,
        limit=5,
        sheet=None,
        source_id=None,
        reviewed_only=False,
        include_internal=False,
    ):
        with self.lock:
            revisions = self.refresh()
            entries, bm25 = self.entries, self.bm25
        if not entries:
            return []
        allowed_indices = [
            index
            for index, e in enumerate(entries)
            if (not sheet or e["sheet"] == sheet)
            and (not source_id or e["source_id"] == source_id)
            and (not reviewed_only or e["reviewed"])
            and (include_internal or not is_internal(e))
        ]
        if not allowed_indices:
            return []
        dense = self.vectors.search(
            self.embedding.query(query),
            list(revisions),
            limit=40,
            parent_ids=[entries[index]["chunk_id"] for index in allowed_indices]
            if len(allowed_indices) < len(entries)
            else None,
        )
        dense_scores = {}
        for hit in dense:
            parent_id = hit["entity"]["parent_id"]
            dense_scores[parent_id] = max(dense_scores.get(parent_id, -1), float(hit["distance"]))
        lexical_scores = bm25.get_scores(tokenize(query))
        lexical_order = sorted(allowed_indices, key=lambda i: lexical_scores[i], reverse=True)[:40]
        lexical_ranks = {
            entries[i]["chunk_id"]: rank
            for rank, i in enumerate(lexical_order, 1)
            if lexical_scores[i] > 0
        }
        dense_order = sorted(dense_scores, key=dense_scores.get, reverse=True)
        dense_ranks = {key: rank for rank, key in enumerate(dense_order, 1)}
        ranked = []
        compact = re.sub(r"\s+", "", query).lower()
        for index in allowed_indices:
            entry = entries[index]
            key = entry["chunk_id"]
            score = dense_scores.get(key, 0)
            aliases = re.split(r"[/、；;]", entry["fields"].get("口语", ""))
            exact = any(
                len(alias.strip()) >= 2 and alias.strip().lower() in compact for alias in aliases
            )
            if score < self.settings.rag_min_score and not exact:
                continue
            fusion = sum(
                1 / (60 + ranks[key]) for ranks in (dense_ranks, lexical_ranks) if key in ranks
            )
            fusion += 0.02 if exact else 0
            ranked.append(
                {
                    **entry,
                    "score": round(score, 5),
                    "bm25_score": round(float(lexical_scores[index]), 5),
                    "fusion_score": round(fusion, 6),
                    "match_type": "hybrid"
                    if key in dense_ranks and key in lexical_ranks
                    else "semantic"
                    if key in dense_ranks
                    else "alias",
                }
            )
        candidates = sorted(
            ranked, key=lambda item: (item["fusion_score"], item["score"]), reverse=True
        )[:12]
        if self.reranker and candidates:
            candidates = [
                entry
                for entry in self.reranker.rank(query, candidates)
                if entry["rerank_score"] >= self.settings.rag_rerank_threshold
            ]
        return candidates[:limit]
