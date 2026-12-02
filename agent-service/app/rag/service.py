from threading import BoundedSemaphore
from time import perf_counter


class KnowledgeService:
    def __init__(self, retriever, generator, settings):
        self.retriever, self.generator, self.settings = retriever, generator, settings
        self.inference_slots = BoundedSemaphore(settings.knowledge_max_concurrency)

    @property
    def strategy(self):
        return self.settings.strategy

    @property
    def entries(self):
        with self.retriever.lock:
            self.retriever.refresh()
            return self.retriever.entries

    def search(self, query, limit=5, **filters):
        # Remote inference is thread-safe. Bound concurrency so a burst of
        # questions cannot exhaust the provider rate limit or the DB pool.
        with self.inference_slots:
            return self.retriever.search(query, limit, **filters)

    def answer(self, query, **filters):
        started = perf_counter()
        sources = self.search(query, self.settings.rag_top_k, **filters)
        return {
            **self.generator.answer(query, sources),
            "retrieval": {
                "strategy": self.strategy,
                "embedding_model": self.settings.embedding_model,
                "latency_ms": round((perf_counter() - started) * 1000),
                "matched": len(sources),
            },
        }

    def status(self):
        return {
            "entries": len(self.entries),
            "sources": len(self.retriever.repo.active()),
            "embedding_model": self.settings.embedding_model,
            "dimension": self.settings.embedding_dimension,
            "vector_store": "milvus",
            "strategy": self.strategy,
            "reranker": self.settings.reranker_display,
            "generation": self.settings.rag_generation,
            "llm_model": self.settings.llm_model if self.settings.rag_generation == "llm" else None,
        }
