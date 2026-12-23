#!/usr/bin/env bash
# 判定結果をコミットして push する。使い方: commit-and-push.sh "メッセージ" パス...
# checkout は persist-credentials: false にしてあり、書き込み用のトークン（GH_TOKEN）はこの処理にだけ渡す。
set -euo pipefail
MSG=$1; shift
git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
git add -A -- "$@"
if git diff --cached --quiet; then echo "変更なし"; exit 0; fi
# 前の手順で置かれたフックは動かさない
git -c core.hooksPath=/dev/null commit -m "$MSG"
auth=(-c core.hooksPath=/dev/null -c credential.helper= -c 'credential.helper=!f() { echo username=x-access-token; echo "password=$GH_TOKEN"; }; f')
git "${auth[@]}" pull --rebase
git "${auth[@]}" push
