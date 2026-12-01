#!/usr/bin/env bash
# Reproducible demo with synthetic data. Run from the repository root: bash examples/demo.sh
# Works on a scratch copy in .demo/ (git-ignored); needs no database and no network.
set -u
rm -rf .demo && mkdir .demo && cp examples/shop.json .demo/shop.json
CS="uv run catalog-sync"
SHOP=".demo/shop.json"
STATE=".demo/state.json"

echo '$ catalog-sync preview examples/feed_2026-11-30.csv'
$CS --now 2026-11-30T12:00:00Z preview examples/feed_2026-11-30.csv --shop $SHOP --state $STATE
echo
echo '$ catalog-sync apply examples/feed_2026-11-30.csv'
$CS --now 2026-11-30T12:01:00Z apply examples/feed_2026-11-30.csv --shop $SHOP --state $STATE | tail -1
echo
echo '$ catalog-sync apply examples/feed_2026-11-30.csv   # same file again'
$CS --now 2026-11-30T12:02:00Z apply examples/feed_2026-11-30.csv --shop $SHOP --state $STATE
echo
echo '$ catalog-sync apply examples/feed_bad_header.csv   # provoked failure'
$CS --now 2026-11-30T12:03:00Z apply examples/feed_bad_header.csv --shop $SHOP --state $STATE
echo "exit code: $?"
echo
echo '$ catalog-sync history'
$CS history --state $STATE
echo
echo '$ catalog-sync history --sku MUG-BLUE'
$CS history --state $STATE --sku MUG-BLUE
