"""自查：把 samples/notes 下的笔记按后端 md_to_plain_text 的方式压平，统计长度与分块数。"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ai_service"))
from prompt import split_content, CHUNK_SIZE  # noqa: E402


def approx_plain(md: str) -> str:
    text = re.sub(r"```.*?```", " ", md, flags=re.S)   # 代码块整体丢弃（近似）
    text = re.sub(r"`[^`]*`", " ", text)
    text = re.sub(r"^\s{0,3}#{1,6}\s*", "", text, flags=re.M)
    text = re.sub(r"[*_>|~-]+", " ", text)
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    return re.sub(r"\s+", " ", text).strip()


base = Path(__file__).resolve().parent / "notes"
for f in sorted(base.glob("*.md")):
    md = f.read_text(encoding="utf-8")
    plain = approx_plain(md)
    chunks = split_content(plain)
    verdict = "可出题" if len(plain) >= 50 else "会报错(不足50字符)"
    print(f"{f.name:<34} md={len(md):>5} plain={len(plain):>5} 块数={len(chunks):>2}  {verdict}")
    for i, c in enumerate(chunks, 1):
        print(f"    chunk{i}: {len(c):>4} 字符 | {c[:40]}...")
