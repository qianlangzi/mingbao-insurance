"""从工作区根目录启动前后端，日志写入 output/，Ctrl+C 停止。"""
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    backend = ROOT / "agent-service"
    interpreter = backend / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not interpreter.exists():
        interpreter = Path(sys.executable)
    npm = shutil.which("npm.cmd" if os.name == "nt" else "npm")
    if not npm or not (ROOT / "frontend/node_modules").exists():
        raise SystemExit("请先在 frontend 目录运行 npm ci")
    output = ROOT / "output"
    output.mkdir(exist_ok=True)
    processes = []
    logs = []
    try:
        for name, command, cwd in [
            ("backend", [str(interpreter), "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8001"], backend),
            ("frontend", [npm, "run", "dev", "--", "--port", "5173", "--strictPort"], ROOT / "frontend"),
        ]:
            log = (output / f"{name}.log").open("w", encoding="utf-8")
            logs.append(log)
            processes.append(subprocess.Popen(command, cwd=cwd, stdout=log, stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0))
        print("车险工作台 http://127.0.0.1:5173", flush=True)
        print("接口文档 http://127.0.0.1:8001/docs", flush=True)
        print("日志目录 output/；Ctrl+C 停止前后端。", flush=True)
        while all(p.poll() is None for p in processes):
            time.sleep(1)
        raise SystemExit("服务已退出，请查看 output/backend.log 和 output/frontend.log")
    except KeyboardInterrupt:
        print("正在停止服务…", flush=True)
    finally:
        for process in processes:
            if process.poll() is None:
                if os.name == "nt":
                    subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
                else:
                    process.terminate()
        for log in logs:
            log.close()


if __name__ == "__main__":
    main()
