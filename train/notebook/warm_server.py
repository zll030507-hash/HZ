"""预热小模型服务：用验证集的 50 句（不用测试集）逐句请求一遍，建立 suffix 推测解码的缓存，并打印本机直连的延迟。
用法：/mnt/workspace/vllm-env/bin/python train/notebook/warm_server.py [--port 18000] [--n 50]
密钥从环境变量 SMALL_MODEL_KEY 读取；只打印延迟和成功数，不打印内容。
"""
import argparse
import json
import os
import time
import urllib.request


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=18000)
    ap.add_argument("--data", default="data/val.jsonl")
    ap.add_argument("--n", type=int, default=50)
    args = ap.parse_args()
    key = os.environ["SMALL_MODEL_KEY"]
    rows = [json.loads(x) for x in open(args.data, encoding="utf-8") if x.strip()][:args.n]
    lat, ok = [], 0
    for r in rows:
        body = {"model": "eduvision-understand", "temperature": 0, "max_tokens": 160,
                "messages": [m for m in r["messages"] if m["role"] != "assistant"],
                "chat_template_kwargs": {"enable_thinking": False}}
        req = urllib.request.Request(f"http://127.0.0.1:{args.port}/v1/chat/completions", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"})
        t0 = time.perf_counter()
        with urllib.request.urlopen(req, timeout=30) as resp:
            out = json.loads(resp.read())["choices"][0]["message"]["content"]
        lat.append(time.perf_counter() - t0)
        ok += "{" in out
    s = sorted(lat)
    tail = s[len(s) // 2:]
    print(json.dumps({"warmed": len(rows), "json_like": ok,
                      "first5_s": [round(x, 3) for x in lat[:5]],
                      "p50_s": round(s[len(s) // 2], 3), "p95_s": round(s[int(0.95 * (len(s) - 1))], 3),
                      "last10_mean_s": round(sum(lat[-10:]) / 10, 3)}, ensure_ascii=False))
    print("预热完成，服务可以使用")


if __name__ == "__main__":
    main()
