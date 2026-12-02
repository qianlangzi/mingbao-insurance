"""Run the isolated, no-key Mingbao portfolio with Docker Compose 2.24.4+."""

import argparse
import hashlib
import json
import os
import secrets
import subprocess
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
PROJECT = "mingbao-portfolio-" + hashlib.sha256(os.fsencode(ROOT)).hexdigest()[:8]
STATE = ROOT / "output" / "portfolio"
ENV_FILE = STATE / ".env"
CORPUS = "tests/fixtures/motor_knowledge.csv"
PROFILE = {
    "PROVIDER_MODE": "native",
    "DEMO_ALLOWED": "false",
    "OCR_ENABLED": "false",
    "PAYMENT_MODE": "offline",
    "PAYMENT_COLLECTOR": "本地评审登记",
    "POLICY_ISSUER": "明保流程评审",
    "EMBEDDING_PROVIDER": "local",
    "EMBEDDING_DIMENSION": "512",
    "RAG_GENERATION": "extractive",
    "RAG_MIN_SCORE": "0.15",
    "RERANKER_ENABLED": "false",
}


def create_environment():
    if ENV_FILE.is_file():
        return
    STATE.mkdir(parents=True, exist_ok=True)
    actors = {
        secrets.token_urlsafe(32): {
            "id": f"portfolio-{role}",
            "role": role,
            "salesperson_id": "REVIEW",
            "name": name,
        }
        for role, name in (
            ("customer", "评审客户"),
            ("salesperson", "评审业务员"),
            ("auditor", "评审审计员"),
        )
    }
    tokens = json.dumps(actors, ensure_ascii=False, separators=(",", ":"))
    values = {
        **PROFILE,
        "POSTGRES_PASSWORD": secrets.token_hex(24),
        "MINIO_ROOT_PASSWORD": secrets.token_hex(24),
        "AUTH_TOKENS": f"'{tokens}'",
    }
    try:
        # Keep a stable set of credentials alongside the named volumes across restarts.
        fd = os.open(ENV_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as out:
        out.write("".join(f"{key}={value}\n" for key, value in values.items()))


def read_environment():
    if not ENV_FILE.is_file():
        raise SystemExit("请先运行 python scripts/portfolio.py up")
    return dict(line.split("=", 1) for line in ENV_FILE.read_text("utf-8").splitlines())


def compose(*args, capture_output=False, check=True):
    state = read_environment()
    env = {
        **os.environ,
        "POSTGRES_PASSWORD": state["POSTGRES_PASSWORD"],
        "MINIO_ROOT_PASSWORD": state["MINIO_ROOT_PASSWORD"],
        "MINGBAO_DATABASE_URL": "",
        "MINGBAO_MIGRATION_DATABASE_URL": "",
        "MINGBAO_ENV_FILE": str(ENV_FILE),
        "MINGBAO_IMAGE_TAG": PROJECT,
    }
    try:
        return subprocess.run(
            [
                "docker",
                "compose",
                "--project-name",
                PROJECT,
                "--env-file",
                str(ENV_FILE),
                "-f",
                "deploy/compose.yml",
                "-f",
                "deploy/compose.app.yml",
                "-f",
                "deploy/compose.portfolio.yml",
                *args,
            ],
            cwd=ROOT,
            env=env,
            check=check,
            stdout=subprocess.PIPE if capture_output else None,
        )
    except FileNotFoundError:
        raise SystemExit("需要可用的 Docker CLI 和 Docker Compose 2.24.4+") from None


def up():
    port = int(os.environ.get("MINGBAO_WEB_PORT") or "8080")
    address = f"http://127.0.0.1:{port}"
    checksum = hashlib.sha256((ROOT / "agent-service" / CORPUS).read_bytes()).hexdigest()
    create_environment()
    # Build the image first because the migration service uses the same tagged API image.
    compose("build", "api", "web", "minio")
    compose("up", "-d", "--wait", "--wait-timeout", "240")
    compose(
        "exec",
        "-T",
        "api",
        "python",
        "-m",
        "scripts.index_knowledge",
        "--source",
        CORPUS,
        "--reviewed-sha256",
        checksum,
        "--reviewer",
        "portfolio-fixture",
    )
    with urlopen(f"{address}/health/ready", timeout=10) as response:
        health = json.load(response)
    if health.get("status") != "ok" or not health.get("knowledge_entries"):
        raise SystemExit("工作台就绪检查失败，或评审知识库为空")
    print(f"明保工作台 {address}")
    print("评审令牌 python scripts/portfolio.py credentials")


def evaluate():
    result = compose(
        "exec",
        "-T",
        "api",
        "python",
        "-m",
        "scripts.evaluate_rag",
        "--profile",
        "offline",
        "--output",
        "-",
        capture_output=True,
        check=False,
    )
    if result.stdout:
        report = json.loads(result.stdout)
        target = STATE / "rag-evaluation.json"
        target.write_bytes(result.stdout)
        print(f"评测 {report['passed']}/{report['total']}，报告 {target}")
    if result.returncode or not result.stdout:
        raise SystemExit(result.returncode or 1)


def credentials():
    tokens = json.loads(read_environment()["AUTH_TOKENS"].strip("'"))
    for token, actor in tokens.items():
        print(f"{actor['name']} ({actor['role']})  {token}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("up", "evaluate", "credentials", "down"))
    command = parser.parse_args().command
    if command == "down":
        compose("down")
        return
    {"up": up, "evaluate": evaluate, "credentials": credentials}[command]()


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as exc:
        raise SystemExit(exc.returncode) from None
