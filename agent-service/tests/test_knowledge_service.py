"""Concurrency guard for knowledge retrieval (no infrastructure required)."""

from dataclasses import replace
from threading import Lock, Thread
from time import sleep

from app.core.config import Settings
from app.rag.service import KnowledgeService


class TrackingRetriever:
    def __init__(self):
        self.lock = Lock()
        self.active = 0
        self.peak = 0

    def search(self, query, limit=5, **filters):
        with self.lock:
            self.active += 1
            self.peak = max(self.peak, self.active)
        sleep(0.05)
        with self.lock:
            self.active -= 1
        return []


class StubGenerator:
    def answer(self, query, sources):
        return {"answer": "", "answer_mode": "abstained", "sources": []}


def test_retrieval_respects_configured_concurrency():
    settings = replace(Settings(), knowledge_max_concurrency=2)
    retriever = TrackingRetriever()
    service = KnowledgeService(retriever, StubGenerator(), settings)
    threads = [Thread(target=lambda: service.search("车险")) for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert retriever.peak == 2
    assert service.strategy == settings.strategy
