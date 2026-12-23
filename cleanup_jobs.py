#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Retention for /data/home/pipeline-jobs.

Triggered by run.py (background, on every job) and by the VPS web service's
timer thread (every few hours, so expired jobs are cleaned even with no new jobs).

Policy:
- Published jobs  (have `PUBLISHED` marker, or a note in notes/ whose filename
  AND `source:` frontmatter match the site repo's src/content/notes/ copy):
  after PUBLISHED_KEEP_DAYS (2) delete heavy intermediates (out/, audio.*,
  *.mp3/mp4/m4a) and keep notes/, meta.json and the marker. Xiaohongshu job
  dirs are keyed by note id and reused on re-runs, so their audio/out are kept.
- Failed / unpublished jobs: delete the whole job dir after FAILED_EXPIRE_DAYS (7).

Usage: python3 cleanup_jobs.py [--dry-run]
"""
import argparse
import os
import shutil
import sys
import time
from pathlib import Path

JOBS = Path(os.environ.get("PIPELINE_JOBS", "/data/home/pipeline-jobs"))
SITE_NOTES = Path(os.environ.get("SITE_NOTES", "/data/home/shipin-biji-repo/src/content/notes"))
PUBLISHED_KEEP_DAYS = 2
FAILED_EXPIRE_DAYS = 7

KEEP_NAMES = {"notes", "meta.json", "PUBLISHED"}
HEAVY_SUFFIXES = (".mp3", ".mp4", ".m4a", ".wav")
REUSE_PLATFORMS = {"xiaohongshu"}  # dirs keyed by note id; audio/out reused on re-runs


def job_age_days(job_dir):
    newest = job_dir.stat().st_mtime
    for f in job_dir.rglob("*"):
        try:
            newest = max(newest, f.stat().st_mtime)
        except OSError:
            pass
    return (time.time() - newest) / 86400.0


def _md_source(md):
    try:
        for line in md.read_text(encoding="utf-8").splitlines()[:20]:
            if line.startswith("source:"):
                return line[len("source:"):].strip()
    except OSError:
        pass
    return ""


def is_published(job_dir):
    if (job_dir / "PUBLISHED").exists():
        return True
    notes = job_dir / "notes"
    if notes.is_dir():
        for md in notes.rglob("*.md"):
            site = SITE_NOTES / md.name
            if site.is_file():
                # same filename is not enough (titles collide); require same source too
                a, b = _md_source(md), _md_source(site)
                if a and b and a == b:
                    return True
    return False


def is_heavy(child):
    if child.is_dir():
        return child.name == "out"
    return child.name.startswith("audio.") or child.suffix.lower() in HEAVY_SUFFIXES


def heavy_children(job_dir):
    """Heavy children that clean_heavy would actually delete for this job."""
    reuse = job_dir.parent.name in REUSE_PLATFORMS
    out = []
    for child in job_dir.iterdir():
        if child.name in KEEP_NAMES or not is_heavy(child):
            continue
        if reuse and (child.name.startswith("audio.") or child.name == "out"):
            continue  # keep reuse cache for xiaohongshu re-runs
        out.append(child)
    return out


def clean_heavy(job_dir, dry):
    for child in heavy_children(job_dir):
        print(f"  clean-heavy: {child}")
        if not dry:
            if child.is_dir():
                shutil.rmtree(child)
            else:
                child.unlink()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    if not JOBS.is_dir():
        print(f"cleanup: no jobs dir {JOBS}")
        return 0

    n_pub = n_exp = 0
    for platform in sorted(p for p in JOBS.iterdir() if p.is_dir()):
        for job in sorted(d for d in platform.iterdir() if d.is_dir()):
            try:
                age = job_age_days(job)
                pub = is_published(job)
                if pub and age >= PUBLISHED_KEEP_DAYS:
                    heavy = heavy_children(job)
                    if not heavy:
                        continue  # already cleaned earlier
                    print(f"[published {age:.1f}d] {job}")
                    clean_heavy(job, args.dry_run)
                    n_pub += 1
                elif (not pub) and age >= FAILED_EXPIRE_DAYS:
                    print(f"[expired   {age:.1f}d] {job}  (remove whole dir)")
                    if not args.dry_run:
                        shutil.rmtree(job)
                    n_exp += 1
            except OSError as e:
                print(f"cleanup: failed for {job}: {e}")
                continue
    print(f"cleanup done: published-cleaned={n_pub}, expired-removed={n_exp}, dry_run={args.dry_run}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
