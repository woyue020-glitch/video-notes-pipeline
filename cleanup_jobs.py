#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Retention for /data/home/pipeline-jobs (run daily via cron).

Policy:
- Published jobs  (have `PUBLISHED` marker, or a note in notes/ whose filename
  exists in the site repo's src/content/notes/): after PUBLISHED_KEEP_DAYS (2)
  delete heavy intermediates (out/, audio.*, *.mp3/mp4/m4a) and keep notes/,
  meta.json and the marker.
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


def job_age_days(job_dir):
    newest = job_dir.stat().st_mtime
    for f in job_dir.rglob("*"):
        try:
            newest = max(newest, f.stat().st_mtime)
        except OSError:
            pass
    return (time.time() - newest) / 86400.0


def is_published(job_dir):
    if (job_dir / "PUBLISHED").exists():
        return True
    notes = job_dir / "notes"
    if notes.is_dir():
        for md in notes.rglob("*.md"):
            if (SITE_NOTES / md.name).is_file():
                return True
    return False


def is_heavy(child):
    if child.is_dir():
        return child.name == "out"
    return child.name.startswith("audio.") or child.suffix.lower() in HEAVY_SUFFIXES


def clean_heavy(job_dir, dry):
    for child in list(job_dir.iterdir()):
        if child.name in KEEP_NAMES or not is_heavy(child):
            continue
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
            age = job_age_days(job)
            pub = is_published(job)
            if pub and age >= PUBLISHED_KEEP_DAYS:
                print(f"[published {age:.1f}d] {job}")
                clean_heavy(job, args.dry_run)
                n_pub += 1
            elif (not pub) and age >= FAILED_EXPIRE_DAYS:
                print(f"[expired   {age:.1f}d] {job}  (remove whole dir)")
                if not args.dry_run:
                    shutil.rmtree(job)
                n_exp += 1
    print(f"cleanup done: published-cleaned={n_pub}, expired-removed={n_exp}, dry_run={args.dry_run}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
