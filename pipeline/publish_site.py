#!/usr/bin/env python3
"""Daily News English: put a built day on the GitHub Pages site and push.

Usage:
  python3 publish_site.py --out OUT --repo REPO_DIR [--budget-mb 900] [--dry-run]

OUT      make_episode.py's --out folder (videos/, archive/, index.html).
REPO_DIR a clone of mobileil32-arch/daily-news-english. A light clone is enough and is what the
         daily run uses (videos are never downloaded):
           git clone --depth 1 --filter=blob:none --sparse https://github.com/mobileil32-arch/daily-news-english REPO_DIR
           git -C REPO_DIR sparse-checkout set archive pipeline

The Pages site must stay under 1 GB, so videos are kept newest-first up to --budget-mb; older
videos are removed from the site and their stories marked "video_removed" (scripts stay).
Prints a JSON summary.
"""
import argparse, glob, json, os, shutil, subprocess, sys

def git(repo, *args, check=True):
    r = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True)
    if check and r.returncode != 0:
        raise SystemExit(f"git {' '.join(args)} failed:\n{r.stdout}\n{r.stderr}")
    return r

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--repo", required=True)
    ap.add_argument("--budget-mb", type=float, default=900)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    out, repo = os.path.abspath(a.out), os.path.abspath(a.repo)

    added = []
    # 1. copy page + archive + new videos
    for rel in ["index.html"] + sorted(os.path.relpath(p, out) for p in glob.glob(os.path.join(out, "archive", "*.json"))):
        dst = os.path.join(repo, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy(os.path.join(out, rel), dst)
        added.append(rel)
    new_videos = sorted(os.path.relpath(p, out) for ext in ("mp4", "m4a") for p in glob.glob(os.path.join(out, "videos", "*." + ext)))
    for rel in new_videos:
        dst = os.path.join(repo, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy(os.path.join(out, rel), dst)
    for rel in (".nojekyll",):
        p = os.path.join(repo, rel)
        if not os.path.exists(p):
            open(p, "w").close()
            added.append(rel)

    # 2. prune old videos to the size budget (newest kept)
    months = {}
    for p in sorted(glob.glob(os.path.join(repo, "archive", "????-??.json"))):
        with open(p, encoding="utf-8") as fh:
            months[p] = json.load(fh)
    stories = []
    for p, mf in months.items():
        for d in mf.get("days", []):
            for s in d.get("stories", []):
                if s.get("video") and not s.get("video_removed"):
                    stories.append((d["date"], s.get("id", ""), p, s))
    stories.sort(key=lambda t: (t[0], t[1]), reverse=True)
    total, removed, changed = 0.0, [], set()
    for date, sid, p, s in stories:
        mb = float(s.get("video_mb") or 8) + (float(s.get("audio_mb") or 4) if s.get("audio") else 0)
        if total + mb <= a.budget_mb:
            total += mb
            continue
        s["video_removed"] = True
        removed.append(s["video"])
        if s.get("audio"):
            removed.append(s["audio"])
        changed.add(p)
    for p in changed:
        with open(p, "w", encoding="utf-8") as fh:
            json.dump(months[p], fh, ensure_ascii=False, indent=1)
        rel = os.path.relpath(p, repo)
        if rel not in added:
            added.append(rel)

    summary = {"added": added + new_videos, "removed_videos": removed, "site_video_mb": round(total, 1)}
    if a.dry_run:
        print(json.dumps(summary, ensure_ascii=False))
        return

    # 3. commit and push
    git(repo, "add", "--sparse", "--", *(added + new_videos))
    for rel in removed:
        git(repo, "rm", "--cached", "--sparse", "--ignore-unmatch", "-q", "--", rel)
        lp = os.path.join(repo, rel)
        if os.path.exists(lp):
            os.remove(lp)
    if not git(repo, "status", "--porcelain").stdout.strip():
        summary["pushed"] = False
        summary["note"] = "nothing to commit"
        print(json.dumps(summary, ensure_ascii=False))
        return
    date = os.path.basename(new_videos[-1])[:10] if new_videos else "update"
    git(repo, "commit", "-q", "-m", f"Daily News English {date}")
    r = git(repo, "-c", "push.negotiate=true", "push", "origin", "HEAD:main", check=False)
    summary["pushed"] = r.returncode == 0
    if r.returncode != 0:
        summary["push_error"] = (r.stderr or r.stdout)[-800:]
    summary["commit"] = git(repo, "rev-parse", "HEAD").stdout.strip()
    print(json.dumps(summary, ensure_ascii=False))
    if r.returncode != 0:
        sys.exit(1)

if __name__ == "__main__":
    main()
