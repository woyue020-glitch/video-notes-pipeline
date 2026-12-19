#!/usr/bin/env bash
# update-site.sh — one-click update of the shipin-biji reading site.
#
# Sequence: checks -> backup dist -> convert.py -> npm run build
#           -> slug check -> deploy from site root -> verify HTTP 401.
# Full process and failure modes: ./更新线上网站.md (same directory).
#
# The site is a Cloudflare Pages Direct Upload project: pushing this
# repo does NOT update the website. This script uploads the built dist/.
#
# Environment (all optional):
#   SITE_DIR       website source dir   (default: ~/workspace/shipin-biji)
#   DEPLOY_HELPER  deploy helper script (default: ~/workspace/custom-connectors/custom.cloudflare/bin/deploy_pages.py)
#                  if missing, falls back to: npx wrangler pages deploy
#   SITE_URL       post-deploy check    (default: https://shipin-biji.pages.dev)
#   PROJECT        Pages project name   (default: shipin-biji)
#   BRANCH         production branch    (default: main)
#   EXPECT_STATUS  unauthenticated HTTP status expected after deploy
#                  (default: 401, the password gate working)
#
# Credentials come from the connector helper or from
# CLOUDFLARE_API_TOKEN / CLOUDFLARE_ACCOUNT_ID in the environment.
# Never put a token, password or account ID in this file.
#
# Usage:
#   bash update-site.sh [--dry-run] [--no-convert]
set -euo pipefail

SITE_DIR="${SITE_DIR:-$HOME/workspace/shipin-biji}"
DEPLOY_HELPER="${DEPLOY_HELPER:-$HOME/workspace/custom-connectors/custom.cloudflare/bin/deploy_pages.py}"
SITE_URL="${SITE_URL:-https://shipin-biji.pages.dev}"
PROJECT="${PROJECT:-shipin-biji}"
BRANCH="${BRANCH:-main}"
EXPECT_STATUS="${EXPECT_STATUS:-401}"

DRY_RUN=0
DO_CONVERT=1
for arg in "$@"; do
  case "$arg" in
    --dry-run) DRY_RUN=1 ;;
    --no-convert) DO_CONVERT=0 ;;
    -h|--help)
      sed -n '2,30p' "$0"
      exit 0
      ;;
    *)
      echo "unknown argument: $arg (try --help)" >&2
      exit 2
      ;;
  esac
done

say() { printf '%s\n' "$*"; }
warn() { printf 'WARNING: %s\n' "$*" >&2; }
die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

run() {
  if [ "$DRY_RUN" -eq 1 ]; then
    say "[dry-run] $*"
  else
    say "+ $*"
    "$@"
  fi
}

# --- checks -------------------------------------------------------------
# In dry-run mode missing paths only warn, so the plan can be reviewed
# on a machine that does not hold the site source.
check_path() {
  if [ ! -e "$1" ]; then
    if [ "$DRY_RUN" -eq 1 ]; then
      warn "missing (ok for dry-run): $1"
    else
      die "missing required path: $1"
    fi
  fi
}

say "SITE_DIR=$SITE_DIR"
say "PROJECT=$PROJECT BRANCH=$BRANCH SITE_URL=$SITE_URL EXPECT_STATUS=$EXPECT_STATUS"
check_path "$SITE_DIR"
check_path "$SITE_DIR/package.json"
# functions/ carries the password gate and the highlights API.
# Deploying without it would publish a private site; never skip.
check_path "$SITE_DIR/functions/_middleware.js"
check_path "$SITE_DIR/functions/api/highlights.js"
if [ "$DO_CONVERT" -eq 1 ]; then
  check_path "$SITE_DIR/convert.py"
fi

USE_HELPER=0
if [ -f "$DEPLOY_HELPER" ]; then
  USE_HELPER=1
  say "deploy via helper: $DEPLOY_HELPER"
else
  warn "deploy helper not found: $DEPLOY_HELPER"
  say "deploy via: npx wrangler pages deploy (needs wrangler login or CLOUDFLARE_API_TOKEN + CLOUDFLARE_ACCOUNT_ID)"
fi

# --- backup previous dist (rollback source) -----------------------------
if [ -d "$SITE_DIR/dist" ]; then
  run rm -rf "$SITE_DIR/.dist-backup"
  run cp -a "$SITE_DIR/dist" "$SITE_DIR/.dist-backup"
  say "previous dist backed up to $SITE_DIR/.dist-backup"
else
  say "no existing dist/ to back up"
fi

# --- convert + build ------------------------------------------------------
if [ "$DO_CONVERT" -eq 1 ]; then
  run bash -c "cd \"$SITE_DIR\" && python3 convert.py"
else
  say "skipping convert.py (--no-convert)"
fi
run bash -c "cd \"$SITE_DIR\" && npm run build"

# --- slug check -----------------------------------------------------------
# Every dist/notes/<slug> should be in ALLOWED_SLUGS, else highlights
# sync for that note returns 400. Warn only; editing is a human step
# (see 更新线上网站.md, checklist item 5).
if [ "$DRY_RUN" -eq 1 ]; then
  say "[dry-run] slug check: dist/notes/* against ALLOWED_SLUGS in functions/api/highlights.js"
elif [ -d "$SITE_DIR/dist/notes" ]; then
  missing=0
  for d in "$SITE_DIR"/dist/notes/*/; do
    [ -d "$d" ] || continue
    slug="$(basename "$d")"
    if ! grep -Fq -- "$slug" "$SITE_DIR/functions/api/highlights.js"; then
      warn "slug not in ALLOWED_SLUGS: $slug"
      missing=1
    fi
  done
  if [ "$missing" -eq 0 ]; then
    say "slug check ok: all dist/notes slugs are in ALLOWED_SLUGS"
  else
    warn "add the slugs above to ALLOWED_SLUGS, then re-run (build is not needed again for functions-only changes, but re-running is safe)"
  fi
  [ -f "$SITE_DIR/dist/index.html" ] || die "dist/index.html missing after build"
else
  die "dist/notes missing after build"
fi

# --- deploy (MUST run from site root so ./functions is included) --------
if [ "$USE_HELPER" -eq 1 ]; then
  run bash -c "cd \"$SITE_DIR\" && python3 \"$DEPLOY_HELPER\" --dir \"$SITE_DIR/dist\" --project \"$PROJECT\" --branch \"$BRANCH\""
else
  run bash -c "cd \"$SITE_DIR\" && npx wrangler pages deploy dist --project-name \"$PROJECT\" --branch \"$BRANCH\""
fi

# --- verify password gate -------------------------------------------------
if [ "$DRY_RUN" -eq 1 ]; then
  say "[dry-run] curl -s -o /dev/null -w '%{http_code}' $SITE_URL/  (expect $EXPECT_STATUS)"
  say "dry-run complete: nothing was built or deployed."
  exit 0
fi

status=""
for attempt in 1 2 3; do
  status="$(curl -s -o /dev/null -w '%{http_code}' --max-time 20 "$SITE_URL/" || echo 000)"
  [ "$status" = "$EXPECT_STATUS" ] && break
  say "verify attempt $attempt: HTTP $status (expect $EXPECT_STATUS), retrying in 10s..."
  sleep 10
done

if [ "$status" = "$EXPECT_STATUS" ]; then
  say "OK: unauthenticated $SITE_URL/ returned $status (password gate working)."
  say "Logged-in content check is the site owner's step."
elif [ "$status" = "403" ]; then
  warn "HTTP 403 is likely local bot protection, not a failed deploy."
  warn "Verify from a server: curl -s -o /dev/null -w '%{http_code}' $SITE_URL/ (expect $EXPECT_STATUS)"
  exit 1
else
  die "unexpected HTTP $status from $SITE_URL/ (expect $EXPECT_STATUS). If the site is reachable without login, functions/ was dropped: redeploy the backup from the site root immediately (see 更新线上网站.md rollback)."
fi
