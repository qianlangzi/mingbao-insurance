"""Create local infrastructure credentials once; never print or overwrite them."""
import secrets
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

if __name__ == "__main__":
    target = ROOT / "deploy/.env"
    if not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("x", encoding="utf-8") as stream:
            stream.write(f"POSTGRES_PASSWORD={secrets.token_hex(24)}\nMINIO_ROOT_PASSWORD={secrets.token_hex(24)}\n")
        print("Created deploy/.env with random local credentials.")
    else:
        print("Using existing deploy/.env.")
