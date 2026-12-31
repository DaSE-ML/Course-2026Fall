#!/usr/bin/env python3
"""截止后把组员（direct 协作者）权限降为 read；助教走 instructors team，不受影响。

2026 秋季学期一次性任务，与 final_snapshot.py 同一批 workflow 执行（先快照、后降权）。
双保险：白名单（instructors 成员）与 admin/maintain 角色一律跳过；单仓失败只记录、不中断。

用法：
  python3 demote_students.py            # 正式执行，写 stats/final-permission-changes.json
  DRY=1 python3 demote_students.py      # 干跑：只打印将降权的名单，不做任何修改
"""
import json
import os
import subprocess
import time
from datetime import datetime, timedelta, timezone

ORG = "DaSE-ML"
GROUPS = [f"ML26-{n:02d}" for n in range(1, 26) if n not in (7, 24)]  # 弃号 07/24
KEEP = {"morningD", "RheinXenon", "marioMLLL", "RuGuoH"}  # instructors 团队成员
DRY = os.environ.get("DRY") == "1"


def api(*args, retry: int = 3):
    """gh api 带重试。注意：修改协作者权限成功时 GitHub 返回 204 无响应体，
    stdout 为空但 returncode 为 0——这是成功，不能当失败重试。"""
    last = ""
    for _ in range(retry):
        p = subprocess.run(["gh", "api", *args], capture_output=True, text=True)
        if p.returncode == 0:
            if not p.stdout.strip():
                return {}
            return json.loads(p.stdout)
        last = p.stderr.strip()
        time.sleep(3)
    raise RuntimeError(f"gh api {' '.join(args[:2])}... 重试 {retry} 次仍失败: {last[:200]}")


def is_privileged(c: dict) -> bool:
    perms = c.get("permissions", {})
    return bool(perms.get("admin") or perms.get("maintain"))


def main():
    now = datetime.now(timezone(timedelta(hours=8)))
    changes, failures = [], []
    for repo in GROUPS:
        try:
            collabs = api(f"repos/{ORG}/{repo}/collaborators?affiliation=direct&per_page=100")
        except RuntimeError as e:
            failures.append({"repo": repo, "error": str(e)})
            print(f"⚠️ {repo}: 列协作者失败 {e}", flush=True)
            continue
        for c in collabs:
            login = c["login"]
            if login in KEEP or is_privileged(c):
                changes.append({"repo": repo, "login": login, "action": "skipped",
                                "reason": "instructor/privileged" if login in KEEP else "admin/maintain"})
                continue
            if DRY:
                print(f"[dry] {repo}: {login} write → read", flush=True)
                changes.append({"repo": repo, "login": login, "before": c.get("role_name", "write"),
                                "action": "would_demote"})
                continue
            try:
                r = api("-X", "PUT", f"repos/{ORG}/{repo}/collaborators/{login}",
                        "-f", "permission=read")
                changes.append({"repo": repo, "login": login, "before": c.get("role_name", "write"),
                                "after": r.get("permissions", "read"), "action": "demoted"})
                print(f"{repo}: {login} → read", flush=True)
            except RuntimeError as e:
                failures.append({"repo": repo, "login": login, "error": str(e)})
                print(f"⚠️ {repo}: {login} 降权失败 {e}", flush=True)

    out = {
        "executed_at": now.isoformat(timespec="seconds"),
        "dry_run": DRY,
        "keep_list": sorted(KEEP),
        "summary": {
            "demoted": sum(1 for x in changes if x["action"] == "demoted"),
            "would_demote": sum(1 for x in changes if x["action"] == "would_demote"),
            "skipped": sum(1 for x in changes if x["action"] == "skipped"),
            "failures": len(failures),
        },
        "changes": changes,
        "failures": failures,
    }
    path = os.path.join("stats", "final-permission-changes.json")
    if not DRY:
        os.makedirs("stats", exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=1)
    print(f"完成：降权 {out['summary']['demoted']}、跳过 {out['summary']['skipped']}、"
          f"失败 {out['summary']['failures']}（dry_run={DRY}）")


if __name__ == "__main__":
    main()
