"""Refresh data/usage.json from the GitHub repository's recent activity.

The public site is static and carries no analytics or runtime third-party
calls, so usage is read from GitHub's own repository insights at build time:
14-day traffic views/clones plus stars, forks and recent commit activity.
The snapshot is committed with the site and shown on #/stats.

Run: uv run python scripts/usage_snapshot.py
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_REPO = "tkla1/cinemelb"
OUT = ROOT / "data" / "usage.json"


def gh_api(path: str) -> object:
    proc = subprocess.run(
        ["gh", "api", path],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    if proc.returncode != 0:
        raise SystemExit(f"gh api {path} failed: {proc.stderr.strip()}")
    return json.loads(proc.stdout)


def traffic(path: str) -> dict:
    data = gh_api(path)
    return {
        "count": int(data.get("count") or 0),
        "uniques": int(data.get("uniques") or 0),
        "daily": [
            [str(row.get("timestamp", ""))[:10], int(row.get("count") or 0),
             int(row.get("uniques") or 0)]
            for row in data.get("daily") or []
        ],
    }


def commit_window(repo: str, since: datetime) -> tuple[int, int]:
    commits = gh_api(
        f"repos/{repo}/commits?since={since.isoformat().replace('+00:00', 'Z')}"
        "&per_page=100"
    )
    rows = commits if isinstance(commits, list) else []
    days = {str(row.get("commit", {}).get("author", {}).get("date", ""))[:10]
            for row in rows}
    days.discard("")
    return len(rows), len(days)


def snapshot(repo: str) -> dict:
    now = datetime.now(timezone.utc).replace(microsecond=0)
    info = gh_api(f"repos/{repo}")
    commits_30d, _ = commit_window(repo, now - timedelta(days=30))
    commits_14d, active_days = commit_window(repo, now - timedelta(days=14))
    return {
        "source": "github",
        "repo": repo,
        "repo_url": f"https://github.com/{repo}",
        "fetched_at": now.isoformat().replace("+00:00", "Z"),
        "window_days": 14,
        "traffic": {
            "views": traffic(f"repos/{repo}/traffic/views"),
            "clones": traffic(f"repos/{repo}/traffic/clones"),
        },
        "repo_stats": {
            "stars": int(info.get("stargazers_count") or 0),
            "forks": int(info.get("forks_count") or 0),
            "watchers": int(info.get("subscribers_count") or 0),
            "open_issues": int(info.get("open_issues_count") or 0),
            "commits_30d": commits_30d,
            "commits_14d": commits_14d,
            "active_days_14d": active_days,
            "pushed_at": info.get("pushed_at") or "",
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=DEFAULT_REPO)
    parser.add_argument("--out", default=str(OUT))
    args = parser.parse_args()
    data = snapshot(args.repo)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    views = data["traffic"]["views"]
    clones = data["traffic"]["clones"]
    print(f"Wrote {out}: views {views['count']} ({views['uniques']} unique), "
          f"clones {clones['count']} ({clones['uniques']} unique), "
          f"{data['repo_stats']['commits_30d']} commits in 30d")
    return 0


if __name__ == "__main__":
    sys.exit(main())
