# -*- coding: utf-8 -*-
"""生成链路端到端基准测试（宿主机运行，服务已启动）。

测量从 POST /api/v1/quizzes/generate/{note_id}/ 到测验状态变为 completed 的
端到端耗时，并记录提交接口耗时与轮询次数。

注意：
- 生成接口默认限流 5/min，因此默认 1 次预热 + 4 次测量，共 5 次请求；
- 若 AI 服务处于 USE_MOCK=true，测得的只是本地编排开销（不含模型推理），
  报告必须明确标注 Mock 口径；
- 生成的测验记录需按 idempotency_key 前缀 "bench-gen-" 在实验后清理。

用法：
    python backend/scripts/benchmark_generation.py --runs 4
"""

import argparse
import csv
import json
import statistics
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime
from pathlib import Path

IDEM_PREFIX = "bench-gen-"


def request_json(method, url, data=None, headers=None, timeout=15):
    body = json.dumps(data).encode("utf-8") if data is not None else None
    hdrs = {"Accept": "application/json"}
    if body is not None:
        hdrs["Content-Type"] = "application/json"
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, data=body, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="replace")
        try:
            return e.code, json.loads(raw)
        except ValueError:
            return e.code, {"detail": raw}
    except urllib.error.URLError as e:
        return 0, {"detail": str(e)}


def percentile(values, p):
    if not values:
        return 0.0
    values = sorted(values)
    k = (len(values) - 1) * p / 100
    lo, hi = int(k), min(int(k) + 1, len(values) - 1)
    return values[lo] + (values[hi] - values[lo]) * (k - lo)


def login(base_url, username, password):
    code, data = request_json(
        "POST", f"{base_url}/api/v1/auth/login/",
        data={"username": username, "password": password}, timeout=10,
    )
    if code != 200 or "access" not in data:
        raise SystemExit(f"登录失败：HTTP {code}")
    return data["access"]


def pick_note(base_url, headers, min_chars=50):
    code, data = request_json(
        "GET", f"{base_url}/api/v1/notes/?page=1&page_size=30", headers=headers
    )
    if code != 200:
        raise SystemExit(f"获取笔记列表失败：HTTP {code}")
    items = data.get("results", data) if isinstance(data, dict) else data
    for item in items:
        code, detail = request_json(
            "GET", f"{base_url}/api/v1/notes/{item['id']}/", headers=headers
        )
        if code != 200:
            continue
        plain = detail.get("content_plain") or ""
        if len(plain) >= min_chars:
            return item["id"], len(plain)
    raise SystemExit("未找到正文长度满足要求的笔记")


def run_one(base_url, headers, note_id, question_count, timeout_s=60.0):
    idem_key = IDEM_PREFIX + uuid.uuid4().hex[:24]
    t0 = time.perf_counter()
    code, payload = request_json(
        "POST", f"{base_url}/api/v1/quizzes/generate/{note_id}/",
        data={"question_count": question_count},
        headers={**headers, "Idempotency-Key": idem_key},
        timeout=30,
    )
    submit_ms = (time.perf_counter() - t0) * 1000
    if code not in (200, 202) or "quiz_id" not in payload:
        return {
            "idem_key": idem_key, "quiz_id": None, "status": f"HTTP {code}",
            "submit_ms": round(submit_ms, 2), "total_ms": None, "polls": 0,
        }
    quiz_id = payload["quiz_id"]
    polls = 0
    deadline = t0 + timeout_s
    while time.perf_counter() < deadline:
        polls += 1
        st_code, st_payload = request_json(
            "GET", f"{base_url}/api/v1/quizzes/{quiz_id}/status/", headers=headers, timeout=10
        )
        if st_code != 200:
            return {
                "idem_key": idem_key, "quiz_id": quiz_id, "status": f"STATUS HTTP {st_code}",
                "submit_ms": round(submit_ms, 2),
                "total_ms": round((time.perf_counter() - t0) * 1000, 2), "polls": polls,
            }
        state = st_payload.get("status")
        if state in ("completed", "failed"):
            return {
                "idem_key": idem_key, "quiz_id": quiz_id, "status": state,
                "submit_ms": round(submit_ms, 2),
                "total_ms": round((time.perf_counter() - t0) * 1000, 2), "polls": polls,
            }
        time.sleep(0.05)
    return {
        "idem_key": idem_key, "quiz_id": quiz_id, "status": "timeout",
        "submit_ms": round(submit_ms, 2),
        "total_ms": round((time.perf_counter() - t0) * 1000, 2), "polls": polls,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--username", default="demo")
    parser.add_argument("--password", default="demo12345")
    parser.add_argument("--runs", type=int, default=4)
    parser.add_argument("--question-count", type=int, default=3)
    parser.add_argument("--out-dir", default="reports/perf")
    args = parser.parse_args()

    token = login(args.base_url, args.username, args.password)
    headers = {"Authorization": f"Bearer {token}"}
    note_id, note_len = pick_note(args.base_url, headers)
    print(f"使用笔记 id={note_id}, content_plain 长度={note_len}")

    # 1 次预热，不计入统计
    warm = run_one(args.base_url, headers, note_id, args.question_count)
    print(f"预热：{warm['status']} {warm['total_ms']} ms")

    rows = [run_one(args.base_url, headers, note_id, args.question_count)
            for _ in range(args.runs)]
    ok = [r["total_ms"] for r in rows if r["status"] == "completed" and r["total_ms"] is not None]

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    csv_path = out_dir / f"generation_mock_{stamp}.csv"
    md_path = out_dir / f"generation_mock_{stamp}.md"

    with csv_path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=["idem_key", "quiz_id", "status", "submit_ms", "total_ms", "polls"])
        writer.writeheader()
        writer.writerows(rows)

    stats = {
        "runs": len(rows),
        "completed": len(ok),
        "min_ms": round(min(ok), 2) if ok else None,
        "mean_ms": round(statistics.mean(ok), 2) if ok else None,
        "p50_ms": round(percentile(ok, 50), 2) if ok else None,
        "p95_ms": round(percentile(ok, 95), 2) if ok else None,
        "max_ms": round(max(ok), 2) if ok else None,
    }
    lines = [
        "# 生成链路端到端基准（Mock 模式）",
        "",
        f"- 时间：{stamp}",
        f"- 地址：{args.base_url}",
        f"- 笔记 id：{note_id}（content_plain {note_len} 字符），每题数：{args.question_count}",
        f"- 预热 1 次，有效测量 {len(rows)} 次；生成接口限流 5/min",
        "- 口径：AI 服务 USE_MOCK=true，不调用外部模型，不含分块/并发/真实推理耗时",
        "",
        "| 序号 | quiz_id | 状态 | 提交耗时(ms) | 端到端(ms) | 轮询次数 |",
        "| ---: | ---: | --- | ---: | ---: | ---: |",
    ]
    for i, r in enumerate(rows, 1):
        lines.append(
            f"| {i} | {r['quiz_id']} | {r['status']} | {r['submit_ms']} | "
            f"{r['total_ms'] if r['total_ms'] is not None else '-'} | {r['polls']} |"
        )
    lines += [
        "",
        f"统计：完成 {stats['completed']}/{stats['runs']}；"
        f"最小 {stats['min_ms']} ms / 均值 {stats['mean_ms']} ms / "
        f"P50 {stats['p50_ms']} ms / P95 {stats['p95_ms']} ms / 最大 {stats['max_ms']} ms",
        "",
        f"清理：删除 idempotency_key 以 `{IDEM_PREFIX}` 开头的测验记录。",
    ]
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    print(json.dumps(stats, ensure_ascii=False, indent=2))
    print(f"\nCSV: {csv_path}\nMD:  {md_path}")


if __name__ == "__main__":
    main()
