"""Single outbound adapter for chat, embeddings and rerank.

All three capabilities use OpenAI-compatible HTTP endpoints. Retries, timeouts,
credential headers and response validation live here so business code stays clean.
"""

import base64
import json
import math
import time

import httpx

RETRYABLE_STATUS = {408, 409, 425, 429, 500, 502, 503, 504}


class ModelGatewayError(RuntimeError):
    """Upstream model service failed; callers map this to a user-facing error."""


def extract_json_object(text):
    """Accept raw JSON, fenced JSON, or a JSON object embedded in prose."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("模型没有返回内容")
    value = text.strip()
    if value.startswith("```"):
        value = value.split("```")[1]
        value = value.removeprefix("json").strip()
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError:
        start, end = value.find("{"), value.rfind("}")
        if start < 0 or end <= start:
            raise ValueError("模型没有返回 JSON 对象") from None
        parsed = json.loads(value[start : end + 1])
    if not isinstance(parsed, dict):
        raise ValueError("模型返回的不是 JSON 对象")
    return parsed


class ModelGateway:
    def __init__(self, settings, client=None):
        self.settings = settings
        self.client = client or httpx.Client(timeout=settings.model_timeout)
        self._owns_client = client is None

    def close(self):
        if self._owns_client:
            self.client.close()

    def _headers(self, key):
        headers = {"Content-Type": "application/json"}
        if key:
            headers["Authorization"] = "Bearer " + key
        return headers

    def _post(self, url, key, payload):
        attempts = self.settings.model_max_retries + 1
        for attempt in range(attempts):
            try:
                response = self.client.post(url, headers=self._headers(key), json=payload)
            except httpx.TimeoutException as exc:
                if attempt + 1 < attempts:
                    self._backoff(attempt)
                    continue
                raise ModelGatewayError("模型服务响应超时") from exc
            except httpx.HTTPError as exc:
                raise ModelGatewayError("模型服务不可达") from exc
            if response.status_code in RETRYABLE_STATUS and attempt + 1 < attempts:
                self._backoff(attempt)
                continue
            if response.status_code >= 400:
                raise ModelGatewayError(f"模型服务返回 HTTP {response.status_code}")
            try:
                return response.json()
            except ValueError as exc:
                raise ModelGatewayError("模型服务响应不是 JSON") from exc
        raise ModelGatewayError("模型服务重试次数已耗尽")

    def _backoff(self, attempt):
        time.sleep(self.settings.model_retry_backoff * (2**attempt))

    def chat(self, messages, max_tokens=None, json_mode=None):
        settings = self.settings
        payload = {
            "model": settings.llm_model,
            "messages": messages,
            "temperature": 0,
        }
        if max_tokens:
            payload["max_tokens"] = max_tokens
        if settings.llm_json_mode if json_mode is None else json_mode:
            payload["response_format"] = {"type": "json_object"}
        data = self._post(
            settings.llm_url + "/chat/completions", settings.llm_key, payload
        )
        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ModelGatewayError("模型响应缺少 choices[0].message.content") from exc
        if not isinstance(content, str) or not content.strip():
            raise ModelGatewayError("模型返回了空内容")
        return content

    def embeddings(self, texts):
        settings = self.settings
        texts = list(texts)
        if not texts:
            return []
        data = self._post(
            settings.embedding_url + "/embeddings",
            settings.embedding_key,
            {"model": settings.embedding_model, "input": texts},
        )
        items = data.get("data", data.get("embeddings")) if isinstance(data, dict) else None
        if not isinstance(items, list) or len(items) != len(texts):
            raise ModelGatewayError("向量服务返回的数量与输入不一致")
        ordered = sorted(
            items, key=lambda item: item.get("index", 0) if isinstance(item, dict) else 0
        )
        vectors = []
        for item in ordered:
            vector = item.get("embedding") if isinstance(item, dict) else None
            if (
                not isinstance(vector, list)
                or len(vector) != settings.embedding_dimension
                or any(
                    not isinstance(value, (int, float))
                    or isinstance(value, bool)
                    or not math.isfinite(value)
                    for value in vector
                )
            ):
                raise ModelGatewayError(
                    f"向量维度或格式不符，期望 {settings.embedding_dimension} 维"
                )
            vectors.append([float(value) for value in vector])
        return vectors

    def rerank(self, query, texts):
        settings = self.settings
        texts = list(texts)
        if not texts:
            return []
        data = self._post(
            settings.reranker_url + "/rerank",
            settings.reranker_key,
            {
                "model": settings.reranker_model,
                "query": query,
                "documents": texts,
                "top_n": len(texts),
            },
        )
        items = (
            data.get("results", data.get("data")) if isinstance(data, dict) else None
        )
        if not isinstance(items, list):
            raise ModelGatewayError("重排服务响应格式不正确")
        scores = [0.0] * len(texts)
        for position, item in enumerate(items):
            if not isinstance(item, dict):
                continue
            index = item.get("index", position)
            value = item.get("relevance_score", item.get("score"))
            if not isinstance(index, int) or not 0 <= index < len(texts):
                continue
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                scores[index] = float(value)
        return scores

    def vision(self, prompt, image_bytes, mime="image/jpeg", max_tokens=1200):
        """Ask a multimodal model to read a document image into structured fields."""
        settings = self.settings
        if not settings.ocr_model:
            raise ModelGatewayError("未配置视觉模型 OCR_MODEL")
        payload = {
            "model": settings.ocr_model,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": f"data:{mime};base64,{base64.b64encode(image_bytes).decode()}"
                            },
                        },
                    ],
                }
            ],
            "temperature": 0,
            "max_tokens": max_tokens,
        }
        data = self._post(settings.llm_url + "/chat/completions", settings.llm_key, payload)
        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ModelGatewayError("视觉模型响应缺少 choices[0].message.content") from exc
        if not isinstance(content, str) or not content.strip():
            raise ModelGatewayError("视觉模型返回了空内容")
        return content

    def check(self):
        """Capabilities probe: a missing /models route is not a service outage."""
        settings = self.settings
        if not settings.llm_url:
            return False
        try:
            response = self.client.get(
                settings.llm_url + "/models",
                headers=self._headers(settings.llm_key),
                timeout=min(settings.model_timeout, 5.0),
            )
        except httpx.HTTPError:
            return False
        return response.status_code < 500
