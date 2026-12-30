"""生成 E1 人工标注工作台（单文件 HTML，无外部依赖、离线可用）。

- 数据源：reports/e1/e1_questions.csv + ai_service/evaluation/dataset.json
- 不展示 LLM 评分列，避免锚定偏差
- 每题 3 个维度 1-5 分：接地性 / 干扰项质量 / 无歧义性
- 自动存 localStorage，可导出或复制完整 human_labels CSV

用法：python ai_service/scripts/make_annotation_tool.py
输出：reports/e1/annotation_tool.html
"""
import csv
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
Q_CSV = ROOT / "reports/e1/e1_questions.csv"
DATASET = ROOT / "ai_service/evaluation/dataset.json"
OUT = ROOT / "reports/e1/annotation_tool.html"

DIMS = [
    ("groundedness_human", "接地性", "正确答案与解析能否由笔记原文支持。5=完全有原文依据；1=无依据或与原文矛盾。"),
    ("distractor_human", "干扰项质量", "错误选项是否合理但错误、有迷惑性。5=三个干扰项均有区分度；1=明显荒谬或多处似是而非。"),
    ("unambiguity_human", "无歧义性", "是否只有一个正确答案、表述无歧义。5=唯一答案且清晰；1=多个答案可成立或含混。"),
]

HTML = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>E1 人工标注工作台</title>
<style>
  * { box-sizing: border-box; }
  body { margin: 0; background: #f4f5f7; color: #1f2329; font: 14px/1.65 system-ui, -apple-system, "Microsoft YaHei", "PingFang SC", sans-serif; }
  header { background: #fff; border-bottom: 1px solid #e4e6eb; padding: 14px 24px; display: flex; flex-wrap: wrap; align-items: center; gap: 16px; position: sticky; top: 0; z-index: 10; }
  h1 { font-size: 16px; margin: 0; font-weight: 600; }
  .progress-wrap { flex: 1; min-width: 160px; max-width: 320px; }
  .progress-bar { height: 6px; background: #e8eaee; border-radius: 3px; overflow: hidden; }
  .progress-fill { height: 100%; width: 0; background: #2f6fed; transition: width .2s; }
  .progress-text { font-size: 12px; color: #646a73; margin-top: 4px; }
  .hint { font-size: 12px; color: #8a8f99; margin-left: auto; }
  main { max-width: 1240px; margin: 20px auto 48px; padding: 0 20px; display: grid; grid-template-columns: minmax(0, 1.25fr) minmax(0, 1fr); gap: 20px; align-items: start; }
  @media (max-width: 900px) { main { grid-template-columns: 1fr; } }
  .card { background: #fff; border: 1px solid #e4e6eb; border-radius: 10px; padding: 20px 22px; }
  .meta { display: flex; gap: 8px; align-items: center; margin-bottom: 12px; }
  .badge { background: #eef3fe; color: #2f6fed; border-radius: 6px; padding: 2px 8px; font-size: 12px; }
  .badge.note { background: #f0f1f4; color: #4e5969; }
  .stem { font-size: 16px; font-weight: 600; line-height: 1.55; margin-bottom: 14px; }
  .options { list-style: none; padding: 0; margin: 0 0 14px; }
  .options li { display: flex; gap: 10px; padding: 7px 10px; border-radius: 6px; margin-bottom: 6px; border: 1px solid #eef0f3; }
  .options li.right { border-color: #9cc3a8; background: #f3fbf5; }
  .opt-key { font-weight: 600; color: #4e5969; flex: none; }
  .options li.right .opt-key { color: #2b8a4b; }
  .answer-line { font-size: 13px; margin-bottom: 12px; }
  .answer-line b { color: #2b8a4b; }
  .explain { background: #fafbfc; border-left: 3px solid #d8dbe0; padding: 10px 12px; border-radius: 0 6px 6px 0; font-size: 13px; color: #3d434c; }
  .explain-title { font-size: 12px; color: #8a8f99; margin-bottom: 4px; }
  .note-card { margin-top: 16px; }
  .note-card summary { cursor: pointer; font-size: 13px; color: #2f6fed; user-select: none; }
  .note-text { margin-top: 10px; font-size: 13px; color: #3d434c; background: #fafbfc; padding: 10px 12px; border-radius: 6px; white-space: pre-wrap; }
  .dim { margin-bottom: 18px; }
  .dim-head { display: flex; justify-content: space-between; align-items: baseline; }
  .dim-title { font-weight: 600; font-size: 14px; }
  .dim-score { font-size: 12px; color: #8a8f99; }
  .dim-desc { font-size: 12px; color: #646a73; margin: 2px 0 8px; }
  .scale { display: grid; grid-template-columns: repeat(5, 1fr); gap: 8px; }
  .scale button { border: 1px solid #d8dbe0; background: #fff; border-radius: 8px; padding: 9px 0; font-size: 14px; color: #3d434c; cursor: pointer; font-family: inherit; transition: all .12s; }
  .scale button:hover { border-color: #2f6fed; color: #2f6fed; }
  .scale button.on { background: #2f6fed; border-color: #2f6fed; color: #fff; font-weight: 600; }
  .nav { display: flex; align-items: center; justify-content: space-between; gap: 10px; margin-top: 20px; padding-top: 16px; border-top: 1px solid #eef0f3; }
  .btn { border: 1px solid #d8dbe0; background: #fff; border-radius: 8px; padding: 8px 16px; font-size: 13px; cursor: pointer; color: #1f2329; font-family: inherit; }
  .btn:hover { border-color: #2f6fed; color: #2f6fed; }
  .btn:disabled { opacity: .4; cursor: default; }
  .btn.primary { background: #2f6fed; border-color: #2f6fed; color: #fff; }
  .btn.primary:hover { background: #235bd0; color: #fff; }
  .dots { display: grid; grid-template-columns: repeat(7, 1fr); gap: 7px; margin-top: 16px; padding-top: 14px; border-top: 1px solid #eef0f3; }
  .dot { position: relative; border: 1px solid #d8dbe0; background: #fff; border-radius: 6px; padding: 5px 0; font-size: 11px; cursor: pointer; color: #646a73; font-family: inherit; }
  .dot.done { background: #e8f1fe; border-color: #b7d0fa; color: #2f6fed; }
  .dot.cur { outline: 2px solid #2f6fed; outline-offset: 1px; }
  .export { margin-top: 14px; display: flex; gap: 8px; flex-wrap: wrap; }
  .export-status { font-size: 12px; color: #2b8a4b; margin-top: 8px; min-height: 18px; }
  dialog { border: none; border-radius: 10px; padding: 18px 20px; width: min(680px, 92vw); box-shadow: 0 12px 40px rgba(0,0,0,.18); }
  dialog::backdrop { background: rgba(0,0,0,.35); }
  dialog h3 { margin: 0 0 10px; font-size: 15px; }
  dialog textarea { width: 100%; height: 160px; font: 12px/1.5 Consolas, monospace; border: 1px solid #d8dbe0; border-radius: 6px; padding: 8px; resize: vertical; }
  dialog .dlg-actions { display: flex; justify-content: flex-end; gap: 8px; margin-top: 10px; }
</style>
</head>
<body>
<header>
  <h1>E1 人工标注</h1>
  <div class="progress-wrap">
    <div class="progress-bar"><div class="progress-fill" id="fill"></div></div>
    <div class="progress-text" id="progText">已完成 0 / 35</div>
  </div>
  <span class="hint">不看 LLM 分数 · 自动保存</span>
</header>
<main>
  <section class="card" id="questionCard">
    <div class="meta">
      <span class="badge" id="cfgBadge"></span>
      <span class="badge note" id="noteBadge"></span>
      <span class="badge note" id="idxBadge"></span>
    </div>
    <div class="stem" id="stem"></div>
    <ul class="options" id="options"></ul>
    <div class="answer-line">正确答案：<b id="answer"></b></div>
    <div class="explain"><div class="explain-title">解析</div><div id="explain"></div></div>
    <details class="note-card">
      <summary>查看对应笔记原文</summary>
      <div class="note-text" id="noteText"></div>
    </details>
  </section>
  <section class="card">
    <div id="dims"></div>
    <div class="nav">
      <button class="btn" id="prevBtn">上一题</button>
      <button class="btn primary" id="nextBtn">下一题</button>
    </div>
    <div class="dots" id="dots"></div>
    <div class="export">
      <button class="btn" id="downloadBtn">下载 human_labels.csv</button>
      <button class="btn" id="copyBtn">复制 CSV 文本</button>
      <button class="btn" id="resetBtn">清空全部</button>
    </div>
    <div class="export-status" id="status"></div>
  </section>
</main>
<dialog id="dlg">
  <h3 id="dlgTitle">CSV 文本</h3>
  <textarea id="dlgText" readonly></textarea>
  <div class="dlg-actions"><button class="btn" id="dlgClose">关闭</button></div>
</dialog>
<script>
const DATA = __DATA__;
const DIMS = __DIMS__;
const KEY = 'e1_annotation_v1';
let state = {};
try { state = JSON.parse(localStorage.getItem(KEY) || '{}') || {}; } catch (e) { state = {}; }
let cur = 0;

function save() { try { localStorage.setItem(KEY, JSON.stringify(state)); } catch (e) {} }
function keyOf(it) { return it.config + '|' + it.note_id + '|' + it.index; }
function rec(it) { const k = keyOf(it); if (!state[k]) state[k] = {}; return state[k]; }
function isDone(it) { const r = rec(it); return DIMS.every(d => r[d.key] >= 1 && r[d.key] <= 5); }
function esc(s) { return String(s == null ? '' : s).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c])); }

function render() {
  const it = DATA.items[cur];
  const r = rec(it);
  document.getElementById('cfgBadge').textContent = it.config;
  document.getElementById('noteBadge').textContent = it.note_id;
  document.getElementById('idxBadge').textContent = '第 ' + (Number(it.index) + 1) + ' 题';
  document.getElementById('stem').textContent = it.stem;
  const opts = it.options.split(' | ');
  const box = document.getElementById('options');
  box.innerHTML = '';
  opts.forEach((o, i) => {
    const letter = 'ABCDEFG'[i];
    const li = document.createElement('li');
    if (letter === String(it.answer).trim().toUpperCase()) li.className = 'right';
    const k = document.createElement('span'); k.className = 'opt-key'; k.textContent = letter;
    const t = document.createElement('span'); t.textContent = String(o).replace(/^\s*[A-Ga-g][\.、:：\)）]\s*/, '');
    li.appendChild(k); li.appendChild(t); box.appendChild(li);
  });
  document.getElementById('answer').textContent = it.answer;
  document.getElementById('explain').textContent = it.explanation;
  document.getElementById('noteText').textContent = it.note_content;

  const dimsBox = document.getElementById('dims');
  dimsBox.innerHTML = '';
  DIMS.forEach(d => {
    const wrap = document.createElement('div'); wrap.className = 'dim';
    const head = document.createElement('div'); head.className = 'dim-head';
    const title = document.createElement('div'); title.className = 'dim-title'; title.textContent = d.label;
    const score = document.createElement('div'); score.className = 'dim-score';
    score.textContent = r[d.key] ? (r[d.key] + ' 分') : '未评';
    head.appendChild(title); head.appendChild(score);
    const desc = document.createElement('div'); desc.className = 'dim-desc'; desc.textContent = d.desc;
    const scale = document.createElement('div'); scale.className = 'scale';
    for (let v = 1; v <= 5; v++) {
      const b = document.createElement('button');
      b.type = 'button'; b.textContent = v;
      if (r[d.key] === v) b.className = 'on';
      b.addEventListener('click', () => { rec(it)[d.key] = v; save(); render(); });
      scale.appendChild(b);
    }
    wrap.appendChild(head); wrap.appendChild(desc); wrap.appendChild(scale);
    dimsBox.appendChild(wrap);
  });

  document.getElementById('prevBtn').disabled = cur === 0;
  document.getElementById('nextBtn').textContent = cur === DATA.items.length - 1 ? '完成' : '下一题';
  document.getElementById('nextBtn').disabled = cur === DATA.items.length - 1 && !isDone(it);

  const dots = document.getElementById('dots');
  dots.innerHTML = '';
  DATA.items.forEach((x, i) => {
    const b = document.createElement('button');
    b.type = 'button'; b.className = 'dot' + (isDone(x) ? ' done' : '') + (i === cur ? ' cur' : '');
    b.textContent = (i + 1);
    b.title = x.config + ' / ' + x.note_id;
    b.addEventListener('click', () => { cur = i; render(); });
    dots.appendChild(b);
  });
  const done = DATA.items.filter(isDone).length;
  document.getElementById('progText').textContent = '已完成 ' + done + ' / ' + DATA.items.length;
  document.getElementById('fill').style.width = (done / DATA.items.length * 100) + '%';
}

function csvCell(s) {
  s = String(s == null ? '' : s);
  return /[",\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
}
function buildCsv() {
  const cols = ['config','note_id','index','stem','options','answer','explanation','groundedness_human','distractor_human','unambiguity_human'];
  const lines = [cols.join(',')];
  DATA.items.forEach(it => {
    const r = rec(it);
    lines.push([it.config, it.note_id, it.index, it.stem, it.options, it.answer, it.explanation,
      r.groundedness_human || '', r.distractor_human || '', r.unambiguity_human || ''].map(csvCell).join(','));
  });
  return lines.join('\r\n') + '\r\n';
}

document.getElementById('prevBtn').addEventListener('click', () => { if (cur > 0) { cur--; render(); } });
document.getElementById('nextBtn').addEventListener('click', () => {
  if (cur < DATA.items.length - 1) { cur++; render(); }
  else {
    const miss = DATA.items.filter(x => !isDone(x)).length;
    setStatus(miss ? ('还有 ' + miss + ' 题未评完，请在下方题号列表中补齐。') : '全部 35 题已评完，可下载 CSV。');
  }
});
const DIM_LABEL = { groundedness_human: '接地性', distractor_human: '干扰项质量', unambiguity_human: '无歧义性' };
function flatDims() {
  const done = DATA.items.filter(isDone);
  if (done.length < 10) return [];
  return Object.keys(DIM_LABEL).filter(k => {
    const vals = done.map(it => rec(it)[k]);
    return new Set(vals).size === 1;
  }).map(k => DIM_LABEL[k]);
}
function warnFlat() {
  const flat = flatDims();
  if (!flat.length) return true;
  return confirm('以下维度全部题目给了同一个分：' + flat.join('、') + '。\n这样算出的 κ 会退化为 0，不能作为一致性证据。确定仍要导出吗？');
}

document.getElementById('downloadBtn').addEventListener('click', () => {
  const miss = DATA.items.filter(x => !isDone(x)).length;
  if (miss && !confirm('还有 ' + miss + ' 题未评完，仍要导出吗？未评项会留空。')) return;
  if (!warnFlat()) return;
  const blob = new Blob(['\ufeff' + buildCsv()], { type: 'text/csv;charset=utf-8' });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = 'human_labels.csv';
  document.body.appendChild(a); a.click(); a.remove();
  setStatus('已导出 human_labels.csv（含 ' + DATA.items.filter(isDone).length + ' 题完整评分）。');
});
document.getElementById('copyBtn').addEventListener('click', async () => {
  if (!warnFlat()) return;
  const csv = buildCsv();
  try { await navigator.clipboard.writeText(csv); setStatus('已复制 CSV 文本到剪贴板。'); }
  catch (e) {
    document.getElementById('dlgText').value = csv;
    document.getElementById('dlg').showModal();
  }
});
document.getElementById('dlgClose').addEventListener('click', () => document.getElementById('dlg').close());
document.getElementById('resetBtn').addEventListener('click', () => {
  if (!confirm('清空全部评分？该操作不可撤销。')) return;
  state = {}; save(); cur = 0; render(); setStatus('已清空。');
});
function setStatus(t) { document.getElementById('status').textContent = t; }
render();
</script>
</body>
</html>
"""


def main():
    with open(DATASET, encoding="utf-8") as f:
        notes = {x["id"]: x["content"] for x in json.load(f)}
    with open(Q_CSV, encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    items = []
    for r in rows:
        items.append({
            "config": r["config"],
            "note_id": r["note_id"],
            "index": r["index"],
            "stem": r["stem"],
            "options": r["options"],
            "answer": r["answer"],
            "explanation": r["explanation"],
            "note_content": notes.get(r["note_id"], ""),
        })
    data = json.dumps({"items": items}, ensure_ascii=False).replace("</", "<\\/")
    dims = json.dumps([{"key": k, "label": l, "desc": d} for k, l, d in DIMS], ensure_ascii=False)
    html = HTML.replace("__DATA__", data).replace("__DIMS__", dims)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(html, encoding="utf-8")
    print(f"已生成标注工作台：{OUT}（{len(items)} 题，{len(html)} 字符）")


if __name__ == "__main__":
    main()
