# 升级说明

## 版本策略

- 数据库结构变更通过 `schema_meta.version` 管理；启动时自动执行增量迁移。
- 破坏性变更会在 CHANGELOG 与本节中标注，并给出迁移步骤。
- 私有接口随小米 App 版本变化时，适配层字段是容错解析：无法识别的记录会被跳过并保留在
  `raw_records` 中，**不会**写入 0 或伪造值。

## 从原始数据重新解析

同步时接口返回的 JSON 会原样存进 `raw_records`。解析规则改进后，可以不请求小米、直接用它重建规范化表：

```bash
docker compose exec api python -m mihp.cli reparse            # 全部可重解析类型
docker compose exec api python -m mihp.cli reparse sleep      # 只重解析睡眠
```

`daily_activity` / `heart_rate` 的原始桶混合了多个上游序列，不支持重解析，需要重新同步。

### schema 3（睡眠分段与全量字段）

升级后首次启动会自动从 `raw_records` 重解析睡眠和运动，无需手动操作：

- 修正睡眠阶段编码（2=深睡、3=浅睡、4=REM、5=清醒）。此前深睡被算作浅睡，REM 与清醒互换。
- 修正睡眠时长口径：上游 `duration` 是睡着的分钟数，不再重复扣除清醒时间；在床时长取入睡到起床。
- 同一晚的中途快照（相同 sid 和入睡时间）合并为一条，旧的快照行会被删除。
- `sleep_sessions` 新增 `segments`（逐段睡眠曲线）与 `details`（上游全部字段：睡眠心率、HRV、血氧、呼吸率等）。
- `workouts.details` 改为保留上游全部字段，不再按白名单筛选。

### schema 4（分钟级活动与多设备原始数据）

- 新增 `activity_minutes`：逐分钟、逐设备的步数、距离、卡路里（两路上游卡路里都保留）。
- `raw_records` 的去重键加入设备：`<series>|<sid>|<time>`。此前同一分钟有多台设备上报时
  （如手环 + 手机 App），只会保留其中一台。升级时存量键就地改写，并自动为
  `daily_activity` / `heart_rate` 排一次历史回填，从小米重新拉取被覆盖的部分。
- 每日总数仍以同步时（全部设备）计算的结果为准，重解析只重建分钟表，不改每日总数。
- 心率保留上游 `type` 原值（`raw_type`），异常心跳保留 `threshold`；0 不再被当作缺失。
- 重解析在后台同步进程中执行，不阻塞网页启动。

### schema 5（运动逐秒明细与 GPS 轨迹）

- 新增 `workout_files`（解密后的原始文件）、`workout_samples`（逐秒样本，含全部维度原值）、
  `workout_track`（GPS 轨迹）。
- 每次运动同步后自动补拉缺明细的运动，每轮最多 15 次运动，历史会在几轮同步内补齐；
  上游没有的文件记为 missing 不再请求，失败的最多重试 3 次。
- `mihp reparse workout_files` 可用已保存的文件离线重建样本与轨迹。

### schema 6

- 记录文件末尾可能带一个 0 样本的空段（实测 v5 骑行），此前会导致整份文件判为无法解析。
  升级时用已保存的文件自动离线重新解析，不请求小米。

### schema 7

- 室内/穿戴设备运动记录的 `value` JSON 中不含 `did`，设备 ID 仅位于外层记录的 `sid` 字段。
  现已在映射 `workouts.details` 时保留外层 `sid` 并支持 `fds_params` 回退读取。升级时自动从
  `raw_records` 离线重新解析 `workouts` 补齐 `sid`，随后下次运动同步会自动补拉逐秒明细。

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

## 从 0.2.x 升级到 0.3.0

0.3.0 包含数据库迁移（schema 3 → 6，见上方各节），升级后首次启动由后台同步进程自动完成：

- 用已保存的原始数据重算睡眠、运动、分钟级活动，不请求小米；
- 原始数据按设备重新建键，并自动排一次历史回填（会按限流从小米重新拉取步数与心率）；
- 之后每次运动同步会逐步下载运动明细文件。

一键升级会自动快照数据库；手动升级请先按「标准升级流程」备份。迁移后旧版本无法正确读取新结构，
回滚需要用升级前的快照恢复。

## 从 0.2.x 升级到 0.3.0

0.3.0 包含数据库迁移（schema 3 → 6，见上方各节），升级后首次启动由后台同步进程自动完成：

- 用已保存的原始数据重算睡眠、运动、分钟级活动，不请求小米；
- 原始数据按设备重新建键，并自动排一次历史回填（会按限流从小米重新拉取步数与心率）；
- 之后每次运动同步会逐步下载运动明细文件。

一键升级会自动快照数据库；手动升级请先按「标准升级流程」备份。迁移后旧版本无法正确读取新结构，
回滚需要用升级前的快照恢复。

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
