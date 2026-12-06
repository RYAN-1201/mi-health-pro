# Mi Health Pro 架构设计

## 1. 系统总览

```
┌──────────────────────────────────────────────────────────────────┐
│  Browser (React + TS + Tailwind)                                 │
│  首页 / 心率 / 睡眠 / 血氧 / 压力 / 运动 / 身体 / 日历 / 同步 / 设置 │
└───────────────▲──────────────────────────────────────────────────┘
                │ REST /api/*        │ MCP /mcp (Streamable HTTP)
┌───────────────┴────────────────────┴─────────────────────────────┐
│  FastAPI 应用（无状态）                                           │
│  ├─ api/routes_*        参数校验 + 鉴权 + 序列化                  │
│  ├─ mcp_server          FastMCP，工具 = 薄封装                    │
│  └─ services/query.py   ★ 唯一查询层（REST 与 MCP 共用）           │
└───────────────▲──────────────────────────────────────────────────┘
                │ 只读查询（WAL 允许并发读）
┌───────────────┴──────────────────────────────────────────────────┐
│  SQLite（WAL, busy_timeout, 单写者）                              │
│  规范化表 8 张 + raw_records + sync_state + sync_jobs             │
│  + sync_chunks + api_keys + app_settings + credentials            │
└───────────────▲──────────────────────────────────────────────────┘
                │ 事务写入 + 任务认领
┌───────────────┴──────────────────────────────────────────────────┐
│  Sync Worker（独立进程 / 容器，可多实例但默认 1）                  │
│  ├─ scheduler  每类型独立间隔 + 到期入队                          │
│  ├─ engine     分块 / 游标 / 重试 / 断点续传 / 幂等 UPSERT         │
│  └─ xiaomi     auth（扫码/续期）+ client（签名/分页/限流）         │
└───────────────▲──────────────────────────────────────────────────┘
                │ HTTPS（RC4 + SHA1 签名）
        https://hlth.io.mi.com  ·  account.xiaomi.com
```

**为什么 worker 独立**：上游把"同步"和"查询"放同一把锁里，长同步会拖住 API。这里 worker 与 API 只通过 SQLite 交互，API 不持有任何同步锁；即使同步卡在 200 页分页，首页仍然毫秒级返回。

---

## 2. 目录结构

```
Mi Health Pro/
├── docker-compose.yml
├── .env.example
├── docs/{RESEARCH,ARCHITECTURE,DEPLOY,UPGRADING}.md
├── backend/
│   ├── pyproject.toml · Dockerfile
│   ├── mihp/
│   │   ├── config.py          环境变量 → Settings
│   │   ├── db.py              连接、迁移、表规格、UPSERT 生成
│   │   ├── security.py        Fernet 凭据加密、API Key 哈希
│   │   ├── models.py          领域模型（pydantic）
│   │   ├── xiaomi/
│   │   │   ├── crypto.py      nonce / 签名 / RC4
│   │   │   ├── auth.py        serviceLogin、扫码、续期、会话缓存
│   │   │   ├── client.py      签名请求、分页、限流、退避
│   │   │   └── mapping.py     原始 JSON → 规范化记录（含 raw 留档）
│   │   ├── services/
│   │   │   ├── query.py       ★ REST + MCP 共享查询层
│   │   │   ├── sync.py        同步引擎
│   │   │   ├── scheduler.py   调度器 + 任务循环
│   │   │   └── posture.py     新鲜度 / stale 判定
│   │   ├── api/
│   │   │   ├── app.py         应用装配、CORS、Host 校验
│   │   │   ├── deps.py        API Key 鉴权
│   │   │   ├── routes_health.py
│   │   │   ├── routes_sync.py
│   │   │   ├── routes_auth.py
│   │   │   └── routes_admin.py
│   │   ├── mcp_server.py
│   │   └── main.py            uvicorn 入口
│   └── tests/
└── frontend/
    ├── package.json · vite.config.ts · tailwind.config.js
    └── src/{pages,components,lib,styles}
```

---

## 3. 数据层

### 3.1 规范化表

八张业务表 + 一张原始表。所有表都有 `user_id`，主键 `(user_id, id)`，`id` 由上游自然键确定性派生 → 重复拉取只会 UPSERT，不会产生重复行。

| 表 | 时间列 | 幂等键 |
| --- | --- | --- |
| `daily_activity` | `date`(YYYY-MM-DD) | `mi:act:{date}` |
| `heart_rate_samples` | `timestamp` | `mi:hr:{ts}` / `mi:rhr:{ts}` |
| `sleep_sessions` | `end_at`（归属起床日） | `mi:sleep:{sid}:{ts}` |
| `workouts` | `start_at` | `mi:work:{sid}:{ts}` |
| `body_measurements` | `timestamp` | `mi:body:{ts}` |
| `spo2_samples` | `timestamp` | `mi:spo2:{ts}` |
| `stress_samples` | `timestamp` | `mi:stress:{ts}` |
| `abnormal_heart_beat_events` | `start_at` | `mi:ahb:{ts}` |
| `raw_records` | `fetched_at` | `(user_id, data_type, source_key)` |

写入统一走 `UPSERT ... ON CONFLICT(user_id,id) DO UPDATE ... WHERE (cols) IS NOT (excluded.cols)`：内容未变时不产生写放大，也不会刷新 `updated_at`，因此"同步成功"不会被伪造。

### 3.2 同步状态

```sql
sync_state(user_id, data_type, cursor_at, last_success_at, last_attempt_at,
           last_error, backfill_done, updated_at, PRIMARY KEY(user_id, data_type))
sync_jobs(id, user_id, data_type, start_date, end_date, mode, status,
          priority, attempts, max_attempts, error, created_at, started_at, finished_at)
sync_chunks(job_id, seq, start_date, end_date, status, records, error, updated_at)
```

- `cursor_at`：该类型**已成功入库**的最大记录时间。游标只在整块提交成功后推进。
- `sync_chunks`：断点续传的粒度。worker 重启后 `running` 的 job 与 chunk 回到 `pending`，从第一个非 `done` 的块继续。
- `mode`：`incremental`（游标回看）/ `backfill`（指定区间补历史）/ `full`（忽略游标重拉窗口）。

---

## 4. 小米适配层（唯一入口）

`mihp/xiaomi/*` 是整个项目**唯一**允许发请求到小米的地方。

### 4.1 会话生命周期

```
Credentials(user_id, pass_token, region)
        │  Fernet 解密（主密钥来自环境）
        ▼
AuthSession  ──serviceLogin──▶ ssecurity + cookies + 轮换后的 passToken
        │                          │
        │  并发 401/403 时         │ 每 30 分钟或失败时刷新
        ▼                          ▼
   client._post_signed()  ◀── signed_nonce
```

- `_reauth_lock` + `auth_epoch`：并发请求同时 401 时只刷一次。
- 刷新成功后**立即把轮换后的 passToken 落库**（上游会轮换），否则重启会掉登录。
- 刷新失败进入冷却窗口（最多 30 s），避免把账号打到风控。

### 4.2 签名

```
nonce        = 8B random || BE32(epoch_ms // 60000)
signed_nonce = SHA256(ssecurity_bytes || nonce)
数据签名      = B64(SHA1("POST&" + path + "&data=" + data [+ "&rc4_hash__=" + h] + "&" + B64(signed_nonce)))
密文          = RC4(signed_nonce, 明文, drop=1024) → B64
提交          = data, rc4_hash__(加密), signature, _nonce
响应          = B64 → RC4 解密 → JSON
```

### 4.3 限流预算

- 令牌桶：`MIHP_RATE_PER_MINUTE`（默认 30），桶容量 5。
- 每个 `_fetch_key` 至少 1 次请求；5 分钟节奏下高优先级类型合计约 6~10 次/分钟，留足余量。
- 识别 `429`、`-20001`、`too many requests`、`system busy`，按 `Retry-After` 或指数退避（1→2→4 s，上限 30 s）冷却，**冷却对全局生效**。

---

## 5. 同步引擎

### 5.1 调度策略

| 数据类型 | 默认间隔 | 回看重叠 | 说明 |
| --- | --- | --- | --- |
| daily_activity | 5 min | 2 天 | 近实时；当天数据会被上游反复修订 |
| heart_rate | 5 min | 1 天 | 采样频率高 |
| spo2 | 10 min | 2 天 | |
| stress | 10 min | 2 天 | |
| sleep | 30 min | 7 天 | 睡眠结算可能延迟 |
| workouts | 30 min | 30 天 | 运动后上报有延迟 |
| body_measurements | 6 h | 30 天 | 体重秤事件稀疏 |
| abnormal_heart_beat | 60 min | 7 天 | |

**5 分钟是默认节奏**，但所有间隔都有下限（`MIHP_MIN_INTERVAL_MINUTES`，默认 5），配置更小的值会被抬到下限，避免无限频率请求。

### 5.2 单类型增量流程

```
end   = 今天（区域时区）
start = max(游标日 - overlap, end - backfill_days)      # incremental
      或 用户指定区间                                    # backfill
      或 end - window                                   # full
按 chunk_days=7 切块
for chunk in chunks:
    if chunk.status == done: continue          # 断点续传
    for attempt in 1..3:
        records = adapter.iter(chunk)          # 上游分页 + 游标循环检测
        mapped  = mapping.map(records, type)   # 容错，缺失字段跳过并计数
        with tx:
            upsert(mapped)                     # 幂等
            save raw_records                   # 原样 JSON
            mark chunk done
            sync_state.cursor_at = max(...)    # 只在提交后推进
        break
    else: mark chunk failed, 记录 error, 停止本类型
```

**不阻塞 API**：worker 进程独立；引擎内同时只处理一个 job，类型之间串行（降低风控面），用户可一次入队多类型。

### 5.3 失败与重试

- 单块 3 次重试，指数退避。
- 认证错误 → 刷新会话后重试一次；仍失败则标记 `auth_error`，任务 `blocked`，UI 提示重新登录。
- 限流 → 尊重 `Retry-After`，任务回 `pending` 并在冷却后继续，不消耗重试次数。
- worker 崩溃：启动时 `running → pending`，chunk 同理。

---

## 6. 查询层（REST 与 MCP 共用）

`services/query.py: QueryService` 是唯一读路径。每个返回值都是：

```json
{
  "status": "ok",
  "data": { ... },
  "meta": {
    "source": "mi_fitness_cloud",
    "data_as_of": "2026-12-06T08:12:00+08:00",
    "last_synced_at": "2026-12-06T09:05:00+08:00",
    "stale": false,
    "timezone": "Asia/Shanghai"
  }
}
```

- `data_as_of`：**数据本身的时间**（最后一条记录）。
- `last_synced_at`：**最近一次成功同步的时间**。
- `stale`：`now - last_synced_at > 该类型的 stale 阈值`。

首页同时展示两者，绝不把历史数据伪装成实时数据。

REST 路由与 MCP 工具都是 `QueryService` 的薄封装，参数与返回结构一致，因此"在 UI 看到的"与"Claude 查到的"必然相同。

---

## 7. MCP

- 传输：**Streamable HTTP**，挂载在 `/mcp`。
- 工具：`health_overview`、`daily_steps`、`heart_rate`、`sleep`、`spo2`、`stress`、`workouts`、`body_measurements`、`trends`、`sync_status`、`trigger_sync`、`data_coverage`。
- 鉴权与 REST 相同（`X-API-Key` / `Authorization: Bearer`）；`trigger_sync` 需要 `sync` scope。
- `trigger_sync` 只**入队**，立即返回 `job_id`，绝不等待同步完成。

---

## 8. 安全

| 面 | 措施 |
| --- | --- |
| 凭据 | Fernet（AES-128-CBC + HMAC）加密，主密钥仅环境变量；`passToken` 与 `ssecurity` 不写日志 |
| API | 可选 API Key（SHA-256 存储，仅展示前缀）；scope `read` / `sync` |
| 浏览器 | CORS 默认同源；Host 头白名单防 DNS rebinding |
| 上游 | 拒绝非 `*.xiaomi.com` / `*.io.mi.com` 的跳转地址 |
| 容器 | 非 root 用户；数据卷权限 0700 |

---

## 9. 前端

- React 18 + TypeScript + Vite + Tailwind。
- 设计语言：Apple 健康 —— 大标题、圆角卡片、细描边、系统字体栈、系统级色彩（红/橙/绿/蓝/紫/青）。
- 图表自绘 SVG（面积图、柱状图、环形进度、睡眠阶段条），不引入通用图表库，保证视觉一致与体积可控。
- 深浅色跟随系统并可手动切换；导航在移动端为底部 Tab Bar，桌面端为侧边栏。
- 每个数据页顶部展示 `last_synced_at` 与 `data_as_of`；数据缺失显示空状态，不补假数据。

---

## 10. 部署

```yaml
services:
  api:    uvicorn mihp.main:app   (读)
  worker: python -m mihp.worker   (写)
  web:    nginx 静态站点 + 反代 /api /mcp
volumes:
  mihp-data: /data                (SQLite + 主密钥)
```

重启后：账号（加密凭据在 SQLite）、数据、同步游标全部从卷恢复；worker 启动时回收未完成任务并继续。
