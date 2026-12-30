"""计算 LLM judge 与人工标注的一致性：二次加权 Cohen's κ + 精确一致率 + Spearman + bootstrap 95% CI。

用法：
1. 先运行 evaluate_ablation.py 生成 reports/e1/e1_questions.csv
2. 运行 make_label_template.py 生成 human_labels.csv
3. 用 reports/e1/annotation_tool.html 完成 1-5 分标注（或手工填写 human_labels.csv）
4. 运行：
   python ai_service/scripts/compute_kappa.py \
     --judge reports/e1/e1_questions.csv \
     --human reports/e1/human_labels.csv \
     --report reports/e1/kappa_report.md

口径说明：
- 只有 1 名人工标注者，计算的是「人工 vs LLM 评审」一致性，论文须写成
  「人工与大模型评审的一致性 κ」，不能写「人工双评 κ」。
- LLM 的 0-1 分值映射回 1-5 整数：round(v * 4 + 1)。
- bootstrap 固定随机种子 seed=42，2000 次，报告 2.5%/97.5% 分位区间；n=35 时区间仅供参考。

判定参考：κ < 0.4 不可信；0.4-0.6 中等；0.6-0.8 较好；> 0.8 很好。
"""
import argparse
import csv
import math
import random

DIMENSIONS = ["groundedness", "distractor", "unambiguity"]
DIM_LABELS = {
    "groundedness": ("接地性", "groundedness_human"),
    "distractor": ("干扰项质量", "distractor_human"),
    "unambiguity": ("无歧义性", "unambiguity_human"),
}


def load_csv(path):
    with open(path, "r", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def weighted_kappa(y1, y2, k=5):
    """二次加权 Cohen's κ（评分 1..k）。"""
    n = len(y1)
    if n == 0:
        return 0.0
    O = [[0] * k for _ in range(k)]
    for a, b in zip(y1, y2):
        O[a - 1][b - 1] += 1
    hist1 = [sum(O[i]) for i in range(k)]
    hist2 = [sum(O[i][j] for i in range(k)) for j in range(k)]
    E = [[hist1[i] * hist2[j] / n for j in range(k)] for i in range(k)]
    W = [[((i - j) ** 2) / ((k - 1) ** 2) for j in range(k)] for i in range(k)]
    num = sum(W[i][j] * O[i][j] for i in range(k) for j in range(k))
    den = sum(W[i][j] * E[i][j] for i in range(k) for j in range(k))
    return 1.0 - num / den if den else 0.0


def exact_agreement(y1, y2):
    if not y1:
        return 0.0
    return sum(1 for a, b in zip(y1, y2) if a == b) / len(y1)


def bootstrap_kappa_ci(y1, y2, k=5, n_boot=2000, seed=42, alpha=0.05):
    """配对 bootstrap 加权 κ 的百分位区间。"""
    n = len(y1)
    if n == 0:
        return (0.0, 0.0)
    rng = random.Random(seed)
    vals = []
    for _ in range(n_boot):
        idx = [rng.randrange(n) for _ in range(n)]
        kb = weighted_kappa([y1[i] for i in idx], [y2[i] for i in idx], k=k)
        vals.append(kb)
    vals.sort()
    lo = vals[int((alpha / 2) * n_boot)]
    hi = vals[min(n_boot - 1, int((1 - alpha / 2) * n_boot))]
    return (lo, hi)


def rank(values):
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        avg = (i + j) / 2.0 + 1
        for k in range(i, j + 1):
            ranks[order[k]] = avg
        i = j + 1
    return ranks


def spearman(x, y):
    if len(x) < 2:
        return 0.0
    rx, ry = rank(x), rank(y)
    mx, my = sum(rx) / len(rx), sum(ry) / len(ry)
    cov = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    vx = sum((a - mx) ** 2 for a in rx)
    vy = sum((b - my) ** 2 for b in ry)
    return cov / math.sqrt(vx * vy) if vx and vy else 0.0


def collect(judge_rows, human_rows):
    """返回 {dim: [(judge_1_5, human_1_5), ...]} 与待补数。"""
    judge_map = {(r["config"], r["note_id"], r["index"]): r for r in judge_rows}
    pairs = {d: [] for d in DIMENSIONS}
    missing = {d: 0 for d in DIMENSIONS}
    for h in human_rows:
        key = (h["config"], h["note_id"], h["index"])
        j = judge_map.get(key)
        if not j:
            continue
        for dim in DIMENSIONS:
            jv = (j.get(dim) or "").strip()
            hv = (h.get(f"{dim}_human") or "").strip()
            if jv == "" or hv == "":
                missing[dim] += 1
                continue
            try:
                jv_i = max(1, min(5, round(float(jv) * 4 + 1)))
                hv_i = int(float(hv))
                if not 1 <= hv_i <= 5:
                    raise ValueError
            except ValueError:
                missing[dim] += 1
                continue
            pairs[dim].append((jv_i, hv_i))
    return pairs, missing


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--judge", default="reports/e1/e1_questions.csv")
    parser.add_argument("--human", default="reports/e1/human_labels.csv")
    parser.add_argument("--report", default="reports/e1/kappa_report.md")
    args = parser.parse_args()

    judge_rows = load_csv(args.judge)
    human_rows = load_csv(args.human)
    pairs, missing = collect(judge_rows, human_rows)

    lines = []
    lines.append("# E1 人工与 LLM 评审一致性（二次加权 Cohen's κ）")
    lines.append("")
    lines.append(f"- 人工标注者：1 名（作者本人）；题目数：{len(human_rows)}")
    lines.append("- 对比口径：人工 1–5 分 vs LLM judge 0–1 分（按 round(v×4+1) 映射到 1–5）")
    lines.append("- 指标：quadratic weighted κ、精确一致率、Spearman ρ、配对 bootstrap 95% CI（2000 次，seed=42）")
    lines.append("- 口径红线：这是「人工 vs LLM 评审」一致性，不是「人工双评 κ」")
    lines.append("")
    lines.append("| 维度 | 样本数 | 缺失 | 加权 κ | 95% CI | 精确一致率 | Spearman ρ |")
    lines.append("|---|---:|---:|---:|---|---:|---:|")

    enough = True
    for dim in DIMENSIONS:
        label, _ = DIM_LABELS[dim]
        ps = pairs[dim]
        n = len(ps)
        if n == 0:
            lines.append(f"| {label} | 0 | {missing[dim]} | - | - | - | - |")
            enough = False
            continue
        j_vals = [p[0] for p in ps]
        h_vals = [p[1] for p in ps]
        k = weighted_kappa(j_vals, h_vals)
        lo, hi = bootstrap_kappa_ci(j_vals, h_vals)
        ea = exact_agreement(j_vals, h_vals)
        rho = spearman(j_vals, h_vals)
        lines.append(f"| {label} | {n} | {missing[dim]} | {k:.3f} | [{lo:.3f}, {hi:.3f}] | {ea:.1%} | {rho:.3f} |")

    if enough:
        lines.append("")
        lines.append("## 结论提示")
        lines.append("")
        for dim in DIMENSIONS:
            label, _ = DIM_LABELS[dim]
            ps = pairs[dim]
            k = weighted_kappa([p[0] for p in ps], [p[1] for p in ps])
            if k < 0.4:
                verdict = "不可信（<0.4）"
            elif k < 0.6:
                verdict = "中等（0.4–0.6）"
            elif k < 0.8:
                verdict = "较好（0.6–0.8）"
            else:
                verdict = "很好（>0.8）"
            lines.append(f"- {label}：κ={k:.3f}，{verdict}")
        lines.append("")
        lines.append("> 注意：n=35，bootstrap CI 较宽；结论只作一致性参考，不宣称 LLM 可替代人工。")

    out = "\n".join(lines) + "\n"
    with open(args.report, "w", encoding="utf-8") as f:
        f.write(out)
    print(out)
    print(f"已写入报告：{args.report}")


if __name__ == "__main__":
    main()
