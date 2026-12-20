# 升级说明

## 版本策略

- 数据库结构变更通过 `schema_meta.version` 管理；启动时自动执行增量迁移。
- 破坏性变更会在 CHANGELOG 与本节中标注，并给出迁移步骤。
- 私有接口随小米 App 版本变化时，适配层字段是容错解析：无法识别的记录会被跳过并保留在
  `raw_records` 中，**不会**写入 0 或伪造值。

## 多设备睡眠统计（数据库版本 3）

按下方流程备份并升级。首次启动会在同一事务中标记已有的重复睡眠，并保留每台设备的记录。
同一账号、同为夜间睡眠或同为小睡的两条记录，重叠时长超过较长一条的一半时，
优先采用睡眠阶段和辅助指标更完整的一条。这是近似规则。已被旧版覆盖且本地没有保留的记录，
只有在云端仍提供时才能通过回填补齐。

接口的 `sessions` 保留去重后的分段明细，`nightly` 按起床日汇总夜间睡眠，排除已标记的小睡。
无法识别的阶段显示为 `unknown`。直接查询 SQLite 时，使用 `effective_sleep_sessions` 视图获取去重后的记录。

## 标准升级流程

```bash
# 1. 备份（数据库 + master.key）
docker run --rm -v mihp-data:/data -v "$PWD":/backup alpine \
  tar czf /backup/mihp-backup-$(date +%F).tar.gz -C /data .

# 2. 拉取新代码
git pull

# 3. 重建并启动
docker compose build --pull
docker compose up -d

# 4. 观察
docker compose logs -f worker
curl -s localhost:8000/api/health
```

## 网页一键升级

启用 `COMPOSE_PROFILES=updater` 后，可在「设置 → 版本与更新」直接升级到最新 Release，
流程与回滚方式见 README「检查更新」一节。升级前的数据库快照在数据卷 `backups/` 下：

```bash
docker compose stop api worker
docker run --rm -v mihp-data:/data alpine sh -c   'cp /data/backups/mihp-before-<tag>-<time>.db /data/mihp.db && rm -f /data/mihp.db-wal /data/mihp.db-shm'
```

## 发版（维护者）

检查更新以 GitHub Release 为准，tag 必须是 `vX.Y.Z`：

1. 同步修改 `backend/pyproject.toml`、`backend/mihp/__init__.py`、`frontend/package.json` 的版本号；
2. 推送后 `gh release create vX.Y.Z --notes "..."`，Release 正文会显示在设置页的更新说明里。

## 从 0.1.x 升级到 0.2.0

0.2.0 新增检查更新与可选的一键升级，没有数据库迁移。0.1.x 没有升级器，需要按上面的标准流程手动升级一次。

## 0.1.0

这是首个公开版本，没有历史迁移。

如果后续调整了 `MIHP_TZ`，历史记录已有的 `local_date` **不会**重算。若确实需要重算：

```sql
-- 仅在明确知道后果时执行；timestamp 为 UTC
UPDATE heart_rate_samples
SET local_date = date(ts, '+8 hours')
WHERE local_date != date(ts, '+8 hours');
```

其他表同理，`sleep_sessions` / `workouts` 使用 `start_at` 或 `end_at`（睡眠归属起床日）。

## 需要重新登录的情况

- 小米侧使 `passToken` 失效（改密码、异地登录风控、长时间未使用）。
- `MIHP_MASTER_KEY` 变更或 `master.key` 丢失，导致已存凭据无法解密。

处理方式：设置页「退出登录」→ 重新扫码。**同步游标与历史数据不会丢失**，重新登录后会从中断处继续。

## 回滚

```bash
git checkout <上一个 tag>
docker compose build
docker compose up -d
```

如果新版本执行了数据库迁移，回滚前请用升级前的备份恢复数据卷；旧版本不会理解新增字段，
但通常可以忽略它们正常读取旧列。
