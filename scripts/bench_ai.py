"""Benchmark do assistente local (Ollama) neste computador.

Uso (com o Ollama rodando):  engine\\.venv\\Scripts\\python -I scripts\\bench_ai.py [modelo]

Mede, para cada tamanho de contexto: carga do modelo, tempo até o primeiro token
(raciocínio e resposta), tokens/s, RAM dos processos do Ollama, VRAM (nvidia-smi,
quando existir), divisão CPU/GPU (`/api/ps`) e o tempo para liberar o modelo.
Ferramenta de desenvolvimento: só fala com 127.0.0.1 e não faz parte do app.
"""

from __future__ import annotations

import csv
import io
import json
import shutil
import subprocess
import sys
import time
import urllib.request

# Uso: bench_ai.py [modelo] [porta] [contextos separados por vírgula] [num_predict]
MODEL = sys.argv[1] if len(sys.argv) > 1 else "qwen3:4b"
PORT = int(sys.argv[2]) if len(sys.argv) > 2 else 11434
CONTEXTS = [int(x) for x in sys.argv[3].split(",")] if len(sys.argv) > 3 else None
NUM_PREDICT = int(sys.argv[4]) if len(sys.argv) > 4 else 1536
BASE = f"http://127.0.0.1:{PORT}"  # somente loopback
SYSTEM = "Você é um assistente financeiro. Responda em português brasileiro, de forma clara e objetiva."
QUESTION = "Explique em até cinco frases o que é conciliação financeira e por que taxas de cartão geram diferenças."
FILLER = "Linha de contexto sintético: pagamento DEMO-PG com valor de R$ 100,00 e taxa de R$ 2,00. "


def _post(path: str, body: dict) -> urllib.request.Request:
    return urllib.request.Request(BASE + path, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})


def _get(path: str) -> dict:
    with urllib.request.urlopen(BASE + path, timeout=10) as r:
        return json.load(r)


def _ram_mb() -> float:
    """Soma do working set de ollama*.exe e llama-server*.exe (tasklist, sem shell)."""
    out = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True, check=False).stdout  # noqa: S607
    total = 0.0
    for row in csv.reader(io.StringIO(out)):
        if len(row) >= 5 and row[0].lower().startswith(("ollama", "llama-server")):
            total += float("".join(ch for ch in row[4] if ch.isdigit())) / 1024
    return total


def _vram_mb() -> str:
    exe = shutil.which("nvidia-smi")
    if not exe:
        return "n/d"
    out = subprocess.run([exe, "--query-gpu=memory.used,utilization.gpu", "--format=csv,noheader,nounits"], capture_output=True, text=True, check=False)
    used, util = (s.strip() for s in out.stdout.split(","))
    return f"{used} MiB ({util}% uso)"


def unload() -> float:
    t = time.perf_counter()
    with urllib.request.urlopen(_post("/api/generate", {"model": MODEL, "keep_alive": 0}), timeout=60):
        pass
    while _get("/api/ps").get("models"):
        time.sleep(0.1)
    return time.perf_counter() - t


def run(num_ctx: int, filler_lines: int, num_predict: int = NUM_PREDICT) -> dict:
    prompt = (FILLER * filler_lines) + "\n\n" + QUESTION
    body = {
        "model": MODEL,
        "stream": True,
        "think": True,
        "keep_alive": "5m",
        "options": {"temperature": 0.2, "num_ctx": num_ctx, "num_predict": num_predict},
        "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}],
    }
    t0 = time.perf_counter()
    first_think = first_answer = None
    answer: list[str] = []
    final: dict = {}
    peak_ram = 0.0
    last_sample = 0.0
    with urllib.request.urlopen(_post("/api/chat", body), timeout=900) as r:
        for line in r:
            d = json.loads(line)
            if "error" in d:
                raise RuntimeError(d["error"][:300])
            msg = d.get("message", {})
            now = time.perf_counter() - t0
            if msg.get("thinking") and first_think is None:
                first_think = now
            if msg.get("content"):
                if first_answer is None:
                    first_answer = now
                answer.append(msg["content"])
            if now - last_sample > 2:
                peak_ram, last_sample = max(peak_ram, _ram_mb()), now
            if d.get("done"):
                final = d
    wall = time.perf_counter() - t0
    ps = _get("/api/ps").get("models", [{}])[0]
    size, vram = ps.get("size", 0), ps.get("size_vram", 0)
    ns = 1e9
    return {
        "num_ctx": num_ctx,
        "prompt_tokens": final.get("prompt_eval_count"),
        "load_s": round(final.get("load_duration", 0) / ns, 2),
        "first_thinking_s": round(first_think, 2) if first_think else None,
        "first_answer_s": round(first_answer, 2) if first_answer else None,
        "eval_tokens": final.get("eval_count"),
        "tokens_per_s": round(final["eval_count"] / (final["eval_duration"] / ns), 1) if final.get("eval_duration") else None,
        "prompt_tokens_per_s": round(final["prompt_eval_count"] / (final["prompt_eval_duration"] / ns), 1) if final.get("prompt_eval_duration") else None,
        "wall_s": round(wall, 2),
        "done_reason": final.get("done_reason"),
        "gpu_share": f"{round(100 * vram / size)}% GPU" if size else "n/d",
        "model_mem_gb": round(size / 1e9, 2),
        "ram_peak_mb": round(max(peak_ram, _ram_mb())),
        "vram": _vram_mb(),
        "answer_chars": len("".join(answer)),
    }


def main() -> None:
    print(f"Ollama {_get('/api/version')['version']} · modelo {MODEL}")
    results = []
    plan = [(c, 0) for c in CONTEXTS] if CONTEXTS else [(2048, 0), (4096, 0), (4096, 60), (8192, 0), (8192, 160)]
    for ctx, filler in plan:
        unload()
        r = run(ctx, filler)
        r["unload_s"] = round(unload(), 2)
        results.append(r)
        print(json.dumps(r, ensure_ascii=False), flush=True)
    print("RESULTADOS_JSON=" + json.dumps(results, ensure_ascii=False))


if __name__ == "__main__":
    main()
