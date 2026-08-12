#!/usr/bin/env python3
"""批量 OCR 桌面截图 → 敏感打码 → 按天合并写入 Obsidian 知识库。

全部本地处理（Ollama qwen2.5vl:3b-16k），支持断点续跑。
用法:
    python3 ingest.py            # 全量
    python3 ingest.py --limit 5  # 只跑前 5 张（测试）
    python3 ingest.py --dry-run  # 只扫描统计，不 OCR
"""

from __future__ import annotations

import argparse
import base64
import json
import re
import sys
import time
import urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta
from pathlib import Path

DESKTOP = Path.home() / "Desktop"
VAULT_OUT = Path.home() / "Documents/Obsidian Vault/📓 日常笔记/截图存档"
WORKDIR = Path.home() / "screenshot-ocr"
RESULT_JSON = WORKDIR / "results.json"
MODEL = "qwen2.5vl:3b-16k"
OLLAMA_URL = "http://localhost:11434/api/generate"
PROMPT = "请把这张截图里的所有文字原样提取出来，保留数字和英文、表格和金额，不要解释，不要添加任何自己的话。"
IMG_EXTS = (".png", ".jpg", ".jpeg", ".heic", ".bmp", ".gif", ".webp")

SOURCE_DIRS = [
    DESKTOP,
    DESKTOP / "STOCK！！！！！！！！",
    DESKTOP / "桌面 - Henry的MacBook Pro",
    DESKTOP / "HENRY_V2_20260729",
    DESKTOP / "海洋无限",
]

# ---------- 敏感内容打码 ----------
MASK_RULES = [
    (re.compile(r"\b1[3-9]\d{9}\b"), "[手机号已打码]"),
    (re.compile(r"\b\d{16,19}\b"), "[卡号已打码]"),
    (re.compile(r"\b\d{17}[\dXx]\b"), "[身份证已打码]"),
    (re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b"), "[密钥已打码]"),
]
SENSITIVE_KEYWORD = re.compile(
    r"验证码|密码|password|cvv|卡号|身份证号|身份证|account\s*(?:no|number)|令牌|token", re.I
)
CODE_LIKE = re.compile(r"(?<![\d.])\d{4,8}(?![\d.])")


def mask_text(text: str) -> str:
    """先按规则打码，再对含敏感关键词的行做数字串打码。"""
    for pat, rep in MASK_RULES:
        text = pat.sub(rep, text)
    out = []
    for line in text.splitlines():
        if SENSITIVE_KEYWORD.search(line):
            line = CODE_LIKE.sub("[数字已打码]", line)
        out.append(line)
    return "\n".join(out)


# ---------- 日期解析 ----------
_DATE_RE = re.compile(r"(20\d{2})[-.]?(\d{1,2})[-.]?(\d{1,2})")


def parse_date(name: str, mtime: float) -> str:
    """优先从文件名取日期（Screenshot/截屏/微信图片），否则用 mtime。"""
    m = _DATE_RE.search(name)
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if 1 <= mo <= 12 and 1 <= d <= 31:
            return f"{y:04d}-{mo:02d}-{d:02d}"
    return datetime.fromtimestamp(mtime).strftime("%Y-%m-%d")


# ---------- 扫描 ----------
def scan() -> list[dict]:
    files = []
    for d in SOURCE_DIRS:
        if not d.exists():
            continue
        for p in d.rglob("*"):
            if p.suffix.lower() in IMG_EXTS:
                try:
                    mtime = p.stat().st_mtime
                except OSError:
                    continue
                rel = p.relative_to(DESKTOP).as_posix() if p.is_relative_to(DESKTOP) else str(p)
                files.append({"path": str(p), "rel": rel, "date": parse_date(p.name, mtime)})
    files.sort(key=lambda f: (f["date"], f["rel"]))
    return files


# ---------- OCR ----------
def ocr(path: str) -> str:
    b64 = base64.b64encode(Path(path).read_bytes()).decode()
    body = json.dumps({
        "model": MODEL,
        "prompt": PROMPT,
        "images": [b64],
        "stream": False,
        "options": {"temperature": 0},
        "keep_alive": "30m",  # 保持模型加载，避免并发间被卸载重载
    }).encode()
    for attempt in range(2):
        try:
            req = urllib.request.Request(OLLAMA_URL, data=body)
            # 300s 覆盖 Ollama 排队时间；单请求排队+推理一般 <120s
            with urllib.request.urlopen(req, timeout=300) as r:
                return json.loads(r.read())["response"].strip()
        except Exception as e:  # noqa: BLE001
            if attempt == 1:
                return f"[OCR失败: {e}]"
            time.sleep(5)
    return "[OCR失败]"


def process_one(f: dict) -> tuple[str, dict]:
    """OCR 单张 + 打码，供并发池调用。读文件失败也记录，不中断整批。"""
    try:
        text = ocr(f["path"])
    except Exception as e:  # noqa: BLE001
        text = f"[OCR失败: {e}]"
    return f["path"], {"path": f["path"], "rel": f["rel"], "date": f["date"],
                       "text": mask_text(text)}


# ---------- 生成 md ----------
def write_days(items: list[dict]) -> dict:
    """按天写 md，返回 {date: count}。"""
    by_day = defaultdict(list)
    for it in items:
        by_day[it["date"]].append(it)

    VAULT_OUT.mkdir(parents=True, exist_ok=True)
    stats = {}
    for date, day_items in sorted(by_day.items()):
        stats[date] = len(day_items)
        body = []
        for it in day_items:
            body.append(f"## {it['rel']}\n\n{it['text']}\n")
        content = (
            f"---\n"
            f"title: 截图存档 {date}\n"
            f"type: archive\n"
            f"topic: 生活事项\n"
            f"tags: [截图, OCR存档]\n"
            f"updated: 2026-08-10\n"
            f"---\n\n"
            f"# 📷 截图存档 {date}\n\n"
            f"> 桌面截图 OCR 存档（本地 qwen2.5vl:3b 转换，敏感内容已打码）。"
            f"共 {len(day_items)} 张，来源：桌面根目录/STOCK/亨利桌面/HENRY_V2/海洋无限。\n\n"
            + "\n".join(body)
        )
        (VAULT_OUT / f"{date}.md").write_text(content, encoding="utf-8")

    # 索引页
    lines = [
        "---",
        "title: 截图存档索引",
        "type: index",
        "topic: 生活事项",
        "updated: 2026-08-10",
        "---",
        "",
        "# 📷 截图存档",
        "",
        "> 桌面近 30 天截图 OCR 文字存档（本地 qwen2.5vl:3b，敏感内容已打码）。",
        "> 全部内容来自本机桌面，未联网。",
        "",
        "| 日期 | 截图数 |",
        "|---|---|",
    ]
    for date, n in sorted(stats.items()):
        lines.append(f"| [[{date}]] | {n} |")
    lines.append("")
    (VAULT_OUT / "index.md").write_text("\n".join(lines), encoding="utf-8")
    return stats


# ---------- 主流程 ----------
def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0, help="只处理前 N 张（测试用）")
    ap.add_argument("--dry-run", action="store_true", help="只扫描统计")
    ap.add_argument("--days", type=int, default=30, help="只处理最近 N 天（默认 30）")
    ap.add_argument("--all", action="store_true", help="不过滤日期，处理全部")
    ap.add_argument("--workers", type=int, default=3, help="并发 OCR worker 数（默认 3）")
    args = ap.parse_args()

    WORKDIR.mkdir(parents=True, exist_ok=True)
    files = scan()
    if not args.all:
        cutoff = (datetime.now() - timedelta(days=args.days)).strftime("%Y-%m-%d")
        files = [f for f in files if f["date"] >= cutoff]
        print(f"扫描到 {len(files)} 张图片（{args.days} 天内，跨 {len({f['date'] for f in files})} 天）")
    else:
        print(f"扫描到 {len(files)} 张图片，跨 {len({f['date'] for f in files})} 天")

    if args.dry_run:
        from collections import Counter
        for date, n in sorted(Counter(f["date"] for f in files).items()):
            print(f"  {date}: {n}")
        return

    # 断点续跑：跳过成功条目；[OCR失败] 的重新入队重试
    done = {}
    if RESULT_JSON.exists():
        try:
            done = {d["path"]: d for d in json.loads(RESULT_JSON.read_text(encoding="utf-8"))}
            print(f"已有 {len(done)} 张完成，其中失败 {sum(1 for d in done.values() if d['text'].startswith('[OCR失败'))} 张将重试")
        except json.JSONDecodeError:
            pass

    todo = [f for f in files
            if f["path"] not in done or done[f["path"]]["text"].startswith("[OCR失败")]
    if args.limit:
        todo = todo[: args.limit]
    print(f"待处理 {len(todo)} 张")

    t0 = time.time()
    done_count = len(done) - len([p for p in done if p not in {f["path"] for f in files}])
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        futures = {ex.submit(process_one, f): f for f in todo}
        for n, fut in enumerate(as_completed(futures), 1):
            try:
                path, rec = fut.result()
            except Exception as e:  # noqa: BLE001 —— 单任务异常不中断整批
                print(f"  任务异常: {e}", flush=True)
                continue
            done[path] = rec
            if n % 10 == 0 or n == len(todo):
                RESULT_JSON.write_text(
                    json.dumps(list(done.values()), ensure_ascii=False, indent=1),
                    encoding="utf-8")
                el = time.time() - t0
                rate = el / n
                remain = (len(todo) - n) * rate
                print(f"[{n}/{len(todo)}] 用时 {el:.0f}s（{rate:.1f}s/张），"
                      f"剩余约 {remain/60:.0f} 分钟", flush=True)

    RESULT_JSON.write_text(json.dumps(list(done.values()), ensure_ascii=False, indent=1),
                           encoding="utf-8")
    stats = write_days(list(done.values()))
    print(f"完成：{len(done)} 张 → {len(stats)} 个按天文件")
    for date, n in sorted(stats.items()):
        print(f"  {date}: {n} 张")


if __name__ == "__main__":
    main()
