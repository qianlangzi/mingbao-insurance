"""OpenAI-compatible embeddings and a deterministic lexical feature space."""

from math import sqrt
from zlib import crc32

from app.providers.model_gateway import ModelGateway
from app.rag.retrieval import tokenize


def build_embedding(settings, gateway=None):
    if settings.embedding_provider == "local":
        return LocalEmbedding(settings)
    return HttpEmbedding(settings, gateway)


class LocalEmbedding:
    """Hash token-presence features into a normalized vector for offline retrieval."""

    def __init__(self, settings):
        self.name = settings.embedding_model
        self.dimension = settings.embedding_dimension

    def close(self):
        pass

    def documents(self, texts):
        return [self.query(text) for text in texts]

    def query(self, text):
        vector = [0.0] * self.dimension
        for token in set(tokenize(text)):
            index = crc32(token.encode("utf-8")) % self.dimension
            vector[index] += 1.0
        norm = sqrt(sum(value * value for value in vector)) or 1.0
        return [value / norm for value in vector]


class HttpEmbedding:
    """Same interface as before (name / dimension / documents / query)."""

    def __init__(self, settings, gateway=None):
        self.settings = settings
        self.gateway = gateway or ModelGateway(settings)
        self._owns_gateway = gateway is None
        self.name = settings.embedding_model
        self.dimension = settings.embedding_dimension

    def close(self):
        if self._owns_gateway:
            self.gateway.close()

    def documents(self, texts):
        texts = list(texts)
        vectors = []
        size = self.settings.embedding_batch_size
        for start in range(0, len(texts), size):
            vectors.extend(self.gateway.embeddings(texts[start : start + size]))
        return vectors

    def query(self, text):
        return self.gateway.embeddings([text])[0]
