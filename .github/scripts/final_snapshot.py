#!/usr/bin/env python3
"""期末提交状态快照：截止后对全部组仓记录所有分支的 HEAD 与文件清单。

2026 秋季学期一次性任务（下学期复用：改 DEADLINE 与对应 workflow 的 cron）。
截止判定以 DEADLINE（提交时间戳）为准，与快照的实际抓取时刻无关：
晚于截止的提交在报告中标注 head_after_deadline=true，供助教区分补交。

用法：
  python3 final_snapshot.py                 # 写 stats/final-submission-snapshot.json 与 -report.md
  python3 final_snapshot.py --out /tmp/x    # 测试：写到指定目录，不落 stats/
"""
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone

DEADLINE = datetime(2026, 12, 31, 20, 0, 0, tzinfo=timezone(timedelta(hours=8)))  # 北京时间
ORG = "DaSE-ML"
GROUPS = [f"ML26-{n:02d}" for n in range(1, 26) if n not in (7, 24)]  # 弃号 07/24
LAB_RE = re.compile(r"(?:^|/)(?:lab|lesson)[_-]?0?([1-8])(?:[^0-9]|$)")


def api(path: str, retry: int = 3):
    """gh api 带重试（网络抖动常见）；GH_TOKEN 由 workflow 注入。"""
    last = ""
    for _ in range(retry):
        p = subprocess.run(["gh", "api", path], capture_output=True, text=True)
        if p.returncode == 0 and p.stdout.strip():
            return json.loads(p.stdout)
        last = p.stderr.strip()
        time.sleep(3)
    raise RuntimeError(f"gh api {path} 重试 {retry} 次仍失败: {last[:200]}")


def lab_counts(paths):
    """按热力图同款口径统计 lab01-08 的文件数（任一分支路径归入一次）。"""
    counts = {f"L{i}": 0 for i in range(1, 9)}
    for p in paths:
        m = LAB_RE.search(p)
        if m:
            counts[f"L{m.group(1)}"] += 1
    return counts


def snapshot_repo(repo: str):
    branches = api(f"repos/{ORG}/{repo}/branches?per_page=100")
    default = next((b["name"] for b in branches if b["name"] in ("main", "master")),
                   branches[0]["name"] if branches else "")
    info = {"default_branch": default, "branches": {}, "recent_commits": []}
    for b in branches:
        name = b["name"]
        head = api(f"repos/{ORG}/{repo}/commits/{name}?per_page=1")
        head = head[0] if isinstance(head, list) else head
        date_raw = head["commit"]["author"]["date"]
        head_date = datetime.fromisoformat(date_raw.replace("Z", "+00:00"))
        tree = api(f"repos/{ORG}/{repo}/git/trees/{head['sha']}?recursive=1")
        paths = [t["path"] for t in tree.get("tree", []) if t["type"] == "blob"]
        info["branches"][name] = {
            "head": {
                "sha": head["sha"],
                "date": date_raw,
                "message": head["commit"]["message"].splitlines()[0][:100],
            },
            "head_after_deadline": head_date > DEADLINE,
            "file_count": len(paths),
            "truncated": bool(tree.get("truncated")),
            "files": paths,
            "lab_file_counts": lab_counts(paths),
        }
    recent = api(f"repos/{ORG}/{repo}/commits?per_page=5")
    info["recent_commits"] = [
        {"date": c["commit"]["author"]["date"],
         "author": c["commit"]["author"]["name"],
         "message": c["commit"]["message"].splitlines()[0][:100]}
        for c in recent
    ]
    return info


def report_md(snap: dict) -> str:
    lines = [
        f"# 期末提交状态快照",
        f"",
        f"- 截止时刻：{DEADLINE.isoformat()}（北京时间 2026-12-31 20:00）",
        f"- 抓取时刻：{snap['captured_at']}",
        f"- 覆盖：{len(snap['repos'])} 个组仓 × 全部分支；文件清单为抓取时刻各分支 HEAD 的完整路径列表",
        f"- 「截止后提交」指该分支 HEAD 的提交时间晚于截止；文件清单反映 HEAD 状态，助教检查时以 JSON 中标注为准",
        "",
        "| 组 | 分支数 | 最后提交（全分支最晚） | 截止后提交的分支 | lab01-08 文件数（全分支合计） |",
        "|---|---|---|---|---|",
    ]
    for repo in GROUPS:
        r = snap["repos"].get(repo)
        if not r:
            lines.append(f"| {repo} | ⚠️ 未采集到 | - | - | - |")
            continue
        heads = [(b["head"]["date"], n, b["head_after_deadline"])
                 for n, b in r["branches"].items()]
        last_date = max(h[0] for h in heads) if heads else "-"
        after = "、".join(n for h in heads if (n := h[1]) and h[2]) or "无"
        totals = {f"L{i}": 0 for i in range(1, 9)}
        for b in r["branches"].values():
            for k, v in b["lab_file_counts"].items():
                totals[k] += v
        labs = " ".join(f"{k}:{v}" for k, v in totals.items())
        lines.append(f"| {repo} | {len(r['branches'])} | {last_date[:16]} | {after} | {labs} |")
    lines.append("")
    lines.append("本报告为机器快照，不构成评分；详细数据见 final-submission-snapshot.json。")
    return "\n".join(lines) + "\n"


def main():
    out_dir = sys.argv[sys.argv.index("--out") + 1] if "--out" in sys.argv else "stats"
    os.makedirs(out_dir, exist_ok=True)
    now = datetime.now(timezone(timedelta(hours=8)))
    snap = {
        "deadline": DEADLINE.isoformat(),
        "captured_at": now.isoformat(timespec="seconds"),
        "repos": {},
    }
    for repo in GROUPS:
        print(f"采集 {repo} ...", flush=True)
        try:
            snap["repos"][repo] = snapshot_repo(repo)
        except Exception as e:  # 单仓失败只记录，不中断其余组仓的采集
            snap["repos"][repo] = {"error": str(e)[:200]}
            print(f"⚠️ {repo} 采集失败：{str(e)[:120]}", flush=True)
    with open(os.path.join(out_dir, "final-submission-snapshot.json"), "w", encoding="utf-8") as f:
        json.dump(snap, f, ensure_ascii=False, indent=1)
    with open(os.path.join(out_dir, "final-submission-report.md"), "w", encoding="utf-8") as f:
        f.write(report_md(snap))
    print(f"完成：{len(snap['repos'])} 个组仓，输出于 {out_dir}/")


if __name__ == "__main__":
    main()
