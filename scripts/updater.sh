#!/bin/sh
# Mi Health Pro 一键升级执行器。
#
# 作为可选的 compose 服务运行（profile: updater），挂载 docker.sock、项目目录与数据卷。
# Web 端只能往 /data/updater/request.json 写一个 tag，真正下载、构建、重启都在这里完成：
#
#   1. 校验 tag 必须是 vX.Y.Z；
#   2. 从 github.com/<repo>/archive/refs/tags/<tag>.tar.gz 下载官方源码；
#   3. 用新源码构建镜像（旧容器继续服务，构建失败不影响现网）；
#   4. 替换项目目录里的代码（保留 .env、data、backups 等本地文件）；
#   5. 重建 api 与 worker。
#
# 数据库快照由 API 在写入请求前完成（SQLite 在线备份），位于 /data/backups/。
set -u

REPO="${MIHP_UPDATE_REPO:-RYAN-1201/mi-health-pro}"
PROJECT=/project
DIR=/data/updater
LOG="$DIR/upgrade.log"
API_UID=10001

mkdir -p "$DIR"
# API 容器以 uid 10001 运行，需要能写入请求文件。
chown "$API_UID:$API_UID" "$DIR" 2>/dev/null || true

now() { date -u +%Y-%m-%dT%H:%M:%SZ; }

# 消息只用固定文案，tag 已校验，无需 JSON 转义。
status() {
  printf '{"state":"%s","tag":"%s","message":"%s","updated_at":"%s"}\n' \
    "$1" "$2" "$3" "$(now)" > "$DIR/status.json.tmp"
  mv "$DIR/status.json.tmp" "$DIR/status.json"
}

fail() {
  echo "[$(now)] FAILED: $2" >> "$LOG"
  status failed "$1" "$2，详见 /data/updater/upgrade.log"
}

COMPOSE_PROJECT=$(docker inspect "$(hostname)" \
  --format '{{ index .Config.Labels "com.docker.compose.project" }}' 2>/dev/null || true)
if [ -z "$COMPOSE_PROJECT" ]; then
  status failed "" "无法识别 compose 项目名，请确认 docker.sock 已挂载"
  sleep 60
  exit 1
fi

upgrade() {
  tag=$1
  : > "$LOG"
  echo "[$(now)] upgrade to $tag (repo $REPO, project $COMPOSE_PROJECT)" >> "$LOG"

  work=$(mktemp -d)

  status running "$tag" "正在下载源码"
  url="https://github.com/$REPO/archive/refs/tags/$tag.tar.gz"
  if ! wget -q -T 60 -O "$work/src.tgz" "$url" >> "$LOG" 2>&1; then
    fail "$tag" "下载源码失败"; return 1
  fi
  mkdir "$work/x"
  if ! tar xzf "$work/src.tgz" -C "$work/x" >> "$LOG" 2>&1; then
    fail "$tag" "解压源码失败"; return 1
  fi
  src=$(find "$work/x" -mindepth 1 -maxdepth 1 -type d | head -n 1)
  if [ -z "$src" ] || [ ! -f "$src/docker-compose.yml" ] || [ ! -f "$src/backend/Dockerfile" ]; then
    fail "$tag" "源码包结构不符合预期"; return 1
  fi

  status running "$tag" "正在构建镜像（现网不受影响）"
  [ -f "$PROJECT/.env" ] && cp "$PROJECT/.env" "$src/.env"
  [ -f "$src/.env" ] || : > "$src/.env"
  if ! docker compose -p "$COMPOSE_PROJECT" -f "$src/docker-compose.yml" \
      --project-directory "$src" build api >> "$LOG" 2>&1; then
    fail "$tag" "构建镜像失败，现网未改动"; return 1
  fi
  rm -f "$src/.env"

  status running "$tag" "正在替换代码"
  for entry in "$src"/* "$src"/.[!.]*; do
    [ -e "$entry" ] || continue
    name=$(basename "$entry")
    case "$name" in
      .env|data|backups|.git) continue ;;
    esac
    rm -rf "${PROJECT:?}/$name"
    cp -a "$entry" "$PROJECT/$name"
  done
  echo "[$(now)] source replaced" >> "$LOG"

  status running "$tag" "正在重启服务"
  if ! docker compose -p "$COMPOSE_PROJECT" -f "$PROJECT/docker-compose.yml" \
      --project-directory "$PROJECT" up -d --no-build api worker >> "$LOG" 2>&1; then
    fail "$tag" "重启服务失败"; return 1
  fi

  echo "[$(now)] done" >> "$LOG"
  status done "$tag" "已升级到 $tag"
  return 0
}

[ -f "$DIR/status.json" ] || status idle "" ""

while :; do
  touch "$DIR/heartbeat"
  if [ -f "$DIR/request.json" ]; then
    tag=$(sed -n 's/.*"tag" *: *"\([^"]*\)".*/\1/p' "$DIR/request.json")
    rm -f "$DIR/request.json"
    if echo "$tag" | grep -Eq '^v[0-9]+\.[0-9]+\.[0-9]+$'; then
      # 心跳在升级期间也要继续，避免界面误判升级器离线。
      ( while :; do touch "$DIR/heartbeat"; sleep 10; done ) &
      beat=$!
      upgrade "$tag"
      rc=$?
      kill "$beat" 2>/dev/null
      [ -n "${work:-}" ] && rm -rf "$work"
      # 成功后退出，让容器按 restart 策略重启，加载新版本的本脚本。
      [ "$rc" -eq 0 ] && exit 0
    else
      status failed "" "请求中的 tag 不合法"
    fi
  fi
  sleep 5
done
