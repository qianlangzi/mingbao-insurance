"""Remote rerank adapter; no local ONNX runtime or worker subprocess."""

from app.core.exceptions import ApplicationError
from app.providers.model_gateway import ModelGateway, ModelGatewayError


class HttpReranker:
    def __init__(self, settings, gateway=None):
        self.settings = settings
        self.gateway = gateway or ModelGateway(settings)
        self._owns_gateway = gateway is None
        self.name = settings.reranker_model

    def close(self):
        if self._owns_gateway:
            self.gateway.close()

    def rank(self, query, candidates):
        try:
            scores = self.gateway.rerank(query, [entry["text"] for entry in candidates])
        except ModelGatewayError as exc:
            raise ApplicationError(
                "重排服务暂时不可用，请稍后重试", 503, "RERANKER_UNAVAILABLE"
            ) from exc
        for entry, score in zip(candidates, scores, strict=True):
            entry["rerank_score"] = score
        return sorted(candidates, key=lambda entry: entry["rerank_score"], reverse=True)
