import base64

import httpx

from app.core.exceptions import ApplicationError


class HttpProvider:
    """网关契约见 docs/integrations.md；通过服务端配置选择，不接收用户传入 URL。"""

    mode = "http"

    def __init__(self, settings, store):
        self.url = settings.gateway_url.rstrip("/")
        self.token = settings.gateway_token
        self.store = store
        self.client = httpx.Client(timeout=20)

    def close(self):
        self.client.close()

    def call(self, operation, payload, key=""):
        try:
            response = self.client.post(
                f"{self.url}/{operation}",
                json=payload,
                headers={
                    "Authorization": f"Bearer {self.token}",
                    "Idempotency-Key": key,
                },
            )
            response.raise_for_status()
            result = response.json()
            if not isinstance(result, dict):
                raise ValueError("invalid result")
            return result
        except (httpx.HTTPError, ValueError) as exc:
            raise ApplicationError(
                "外部服务暂时不可用，进度已保留，请稍后重试",
                502,
                "PROVIDER_UNAVAILABLE",
            ) from exc

    def ocr(self, kind, content, case):
        return self.call(
            "ocr",
            {
                "kind": kind,
                "content_base64": base64.b64encode(content).decode(),
                "case_id": case["id"],
            },
        )

    def renewal(self, identifier, actor):
        return self.call(
            "renewal",
            {
                "identifier": identifier,
                "actor_id": actor["id"],
                "actor_role": actor["role"],
                "salesperson_id": actor["salesperson_id"],
            },
        )

    def quote(self, case):
        return self.call(
            "quote",
            {
                "case_id": case["id"],
                "vehicle": case["vehicle"],
                "identity": case["identity"],
                "plan": case["plan"],
                "salesperson_id": case["salesperson_id"],
            },
            f"quote:{case['id']}:{case['version']}",
        )

    def underwrite(self, case, scenario):
        documents = [
            {
                "kind": doc["kind"],
                "mime": doc["mime"],
                "content_base64": base64.b64encode(self.store.read(doc["object_key"])).decode(),
            }
            for doc in case["documents"].values()
        ]
        return self.call(
            "underwrite",
            {"case_id": case["id"], "quote": case["quote"], "documents": documents},
            f"underwrite:{case['id']}:{case['version']}",
        )

    def create_payment(self, case):
        return self.call(
            "payments",
            {
                "case_id": case["id"],
                "quote_id": case["quote"]["id"],
                "amount_cents": case["quote"]["total_cents"],
            },
            f"payment:{case['quote']['id']}",
        )

    def payment_status(self, case):
        return self.call("payments/query", {"id": case["payment"]["id"]})

    def cancel_payment(self, case):
        return self.call(
            "payments/cancel",
            {"id": case["payment"]["id"]},
            f"cancel:{case['payment']['id']}",
        )

    def issue_policy(self, case):
        return self.call(
            "policies",
            {
                "case_id": case["id"],
                "payment_id": case["payment"]["id"],
                "quote_id": case["quote"]["id"],
            },
            f"policy:{case['payment']['id']}",
        )

    def handoff(self, case, reason):
        return self.call(
            "handoffs",
            {
                "case_id": case["id"],
                "salesperson_id": case["salesperson_id"],
                "reason": reason,
            },
            f"handoff:{case['id']}:{case['version']}",
        )
