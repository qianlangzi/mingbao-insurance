"""Offline stand-in for an OpenAI-compatible model service (verification only).

Usage:
    python tests/tools/mock_model_server.py --port 11436 --dimension 1024
Then, in the same shell, override the endpoint before running check_models/dev:
    LLM_BASE_URL=http://127.0.0.1:11436/v1 LLM_API_KEY=mock ...
The embeddings are deterministic word hashes, NOT a real semantic model.
Never point a production configuration at this server.
"""

import argparse
import json
import math
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DIMENSION = 1024


def vector(text):
    values = [0.0] * DIMENSION
    for word in set(text.lower().split()):
        values[zlib.crc32(word.encode()) % DIMENSION] += 1.0
    for index in range(0, len(text) - 1):
        bigram = text[index : index + 2]
        values[zlib.crc32(bigram.encode()) % DIMENSION] += 0.5
    norm = math.sqrt(sum(value * value for value in values)) or 1.0
    return [round(value / norm, 8) for value in values]


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def _send(self, payload, status=200):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _vision(self, parts):
        """Deterministic document read; the real value lives in the provider contract."""
        text = "".join(part.get("text", "") for part in parts if part.get("type") == "text")
        if "身份号码" in text or "人像面" in text:
            fields = {"applicant_name": "张示例", "applicant_id": "110101199001011234"}
        elif "国徽面" in text:
            fields = {"valid_until": "长期"}
        elif "副页" in text:
            fields = {"seats": "5", "license_valid_until": "2027-06-01"}
        else:
            fields = {
                "plate": "沪A12345",
                "vin": "LSVAB1234N1234567",
                "owner_name": "张示例",
                "brand": "大众朗逸 1.5L",
                "registration_date": "2022-06-01",
                "use_type": "家庭自用",
                "vehicle_type": "客车",
                "energy": "燃油",
                "license_valid_until": "2027-06-01",
            }
        return json.dumps(fields, ensure_ascii=False)

    def do_GET(self):
        if self.path.endswith("/models"):
            self._send({"data": [{"id": "mock-chat"}, {"id": "mock-embedding"}]})
        else:
            self._send({"error": "not found"}, 404)

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        payload = json.loads(self.rfile.read(length) or b"{}")
        if self.path.endswith("/chat/completions"):
            first = payload["messages"][0]["content"]
            if isinstance(first, list):
                self._send({"choices": [{"message": {"content": self._vision(first)}}]})
                return
            system = first
            if "知识助手" in system:
                content = json.dumps(
                    {"answer": "依据资料回答 [1]", "citations": [1], "supported": True},
                    ensure_ascii=False,
                )
            else:
                content = json.dumps(
                    {"intent": "knowledge", "patch": {}, "reply": ""}, ensure_ascii=False
                )
            self._send({"choices": [{"message": {"content": content}}]})
        elif self.path.endswith("/embeddings"):
            self._send(
                {
                    "data": [
                        {"index": index, "embedding": vector(text)}
                        for index, text in enumerate(payload["input"])
                    ]
                }
            )
        elif self.path.endswith("/rerank"):
            query = set(payload["query"])
            scores = [
                {"index": index, "relevance_score": round(len(query & set(text)) / 100, 6)}
                for index, text in enumerate(payload["documents"])
            ]
            self._send({"results": scores})
        else:
            self._send({"error": "not found"}, 404)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=11436)
    parser.add_argument("--dimension", type=int, default=1024)
    args = parser.parse_args()
    DIMENSION = args.dimension
    print(f"mock model service on http://127.0.0.1:{args.port}/v1 (dim={DIMENSION})", flush=True)
    ThreadingHTTPServer(("127.0.0.1", args.port), Handler).serve_forever()
