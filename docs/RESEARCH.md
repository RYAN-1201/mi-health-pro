# 上游项目调研报告

> 调研时间：2026-12-06 · 调研方式：逐仓库克隆源码并阅读实现（非仅 README）
> 本地快照位于 `_research/`，仅用于对照，不参与构建，也不进入 Git 历史。

## 0. 结论摘要

五个项目可以分成两类：

| 类别 | 项目 | 对 Mi Health Pro 的价值 |
| --- | --- | --- |
| **服务端数据中枢** | `mi-fitness-mcp-cn`、`mi-health-mcp` | 唯一可用的"认证 + 云端拉取 + SQLite + 同步游标 + MCP"完整链路，是主要参考 |
| **设备端 / 集成端** | `MiFitnessHass`、`mi_fitness_data_bridge`、`better-mi-fitness-sync` | 提供登录分支（验证码 / 二次验证）、水印增量、运动明细（FDS + GPS）、原生 App 的多平台实现 |

技术上的关键事实（五个仓库彼此独立实现，但在协议层完全一致）：

1. **中国区云端数据网关**：`https://hlth.io.mi.com`（其他区域为 `https://{region}.hlth.io.mi.com`，已知 `ru/de/i2/sg/us`）。中国区请求时区固定 **UTC+8**。
2. **认证**：`account.xiaomi.com/pass/serviceLogin?sid=miothealth` → 返回 `&&&START&&&` 前缀的 JSON，含 `ssecurity`、`passToken`、`location`；跟随 `location` 到 STS 收集 `serviceToken` 等 Cookie。此后所有数据请求只依赖 **`userId` + `passToken` + `ssecurity` + Cookie**，可长期复用并自动轮换。
3. **请求签名**（所有实现一致）：每个请求生成 8 字节随机 + 4 字节 `floor(epoch_ms/60000)` 的 nonce → `signed_nonce = SHA256(ssecurity_bytes + nonce)`；请求体 `data` 与 `rc4_hash__` 用 `signed_nonce` 做 **RC4 加密（丢弃前 1024 字节 keystream）**；签名算法为 `base64(SHA1(method & path & k=v... & base64(signed_nonce)))`。
4. **数据类型键**：`steps`、`calories`、`heart_rate`、`resting_heart_rate`、`sleep`、`weight`、`spo2`、`stress`、`abnormal_heart_beat`。
5. **分页**：响应含 `has_more` 与 `next_key`，必须做游标循环检测（上游偶发返回重复 `next_key`）。
6. **扫码登录**：`account.xiaomi.com/longPolling/loginUrl` 取 `loginUrl` + `lp`，把 `loginUrl` 渲染成二维码，轮询 `lp` 直到返回 `code=0` 且带 `userId` / `passToken`。

---

## 1. 逐项目分析

### 1.1 `HUAYUE1024/mi-fitness-mcp-cn`

| 项 | 内容 |
| --- | --- |
| 定位 | 本地优先的小米运动健康数据中枢：MCP + REST + CLI + Web 仪表盘 |
| 语言/栈 | Python 3.11+，httpx、pydantic v2、keyring、MCP SDK；Web 为**零构建**原生 JS + CSS（无框架） |
| 认证 | Cookie 注入式 `serviceLogin`（`userId` + `passToken`），运行期自动刷新，401/403 合并刷新（`_reauth_lock` + `_auth_epoch`） |
| 拉取 | `POST /app/v1/data/get_fitness_data_by_time`（按 key + 时间范围）；运动 `POST /app/v1/data/get_sport_records_by_time` |
| 存储 | SQLite，`COMMON_COLUMNS` + 声明式 `Table` 规格驱动 DDL/UPSERT/索引；`PRIMARY KEY(user_id, id)`；UPSERT 带 `WHERE ... IS NOT` 只在内容变化时更新 |
| 同步 | 按数据类型独立游标（`sync_state.last_record_timestamp`），默认回看 30 天、7 天分块，块内成功才推进游标；受控并发（默认 3） |
| 限流 | 429 / "system busy" 识别 + `Retry-After` + 指数退避 + 全局冷却窗口；并发上限可配 |
| MCP | 自研 JSON 工具分发（非 SDK），约 20 个工具 |
| 亮点 | 密钥存系统 keyring；Host 白名单 + CORS 收紧防 DNS rebinding；缓存分层 TTL；分块级进度回调 |
| 短板 | REST 是可选依赖；无定时调度器（靠启动/手动）；Web 用原生 JS，改造成本高；无 Docker |
| 许可证 | **MIT**（Copyright 2026 Aleksej Kubulashvili） |

### 1.2 `lyizhuo/mi-health-mcp`

| 项 | 内容 |
| --- | --- |
| 定位 | 同作者的下一代重构：本地优先 + REST + MCP + 定时同步 + Docker |
| 语言/栈 | Python 3.12+，FastAPI、MCP SDK (**Streamable HTTP**)、React + Vite + ECharts、Docker Compose |
| 认证 | **扫码登录**（`longPolling/loginUrl` + 轮询 `lp`）+ 浏览器 STS 回调；后台管理员会话（itsdangerous + argon2 密码哈希）+ CSRF |
| 凭据 | `cryptography.Fernet` 加密存 SQLite，主密钥来自 `MI_HEALTH_MASTER_KEY` 环境变量（**不落库**） |
| 同步 | 独立 worker 进程：`sync_jobs` 队列表 + `claim_job`，按类型间隔调度（高 30 min / 低 12 h），分 7 天块，回看重叠（活动/心率 2 天、睡眠 7 天、运动/体重 30 天） |
| 断点 | `reset_running_jobs()` 在 worker 启动时把 `running` 任务重新入队 |
| MCP | FastMCP，`streamable_http_path="/"`，`TransportSecuritySettings.allowed_hosts` 白名单 |
| 亮点 | 权限分层（API Key + scope `read`/`sync`）；`data_as_of` / `stale` 明示新鲜度 |
| 短板 | 无历史回填 UI；无卡片/图表精致度；ECharts 包体大；worker 与 API 共享 SQLite 写入 |
| 许可证 | **MIT** |

### 1.3 `batareya16/MiFitnessHass`

| 项 | 内容 |
| --- | --- |
| 定位 | Home Assistant 集成（传感器 + 卡片） |
| 语言/栈 | Python（requests）、HA `DataUpdateCoordinator`、Lovelace 自定义卡片 |
| 认证 | **账号密码直登**三/七步流程：`serviceLogin` 取 `_sign` → `serviceLoginAuth2` 提交 MD5(密码) → 跟随 `location` 到 STS 取 `serviceToken`；完整支持**图形验证码**与**邮箱/手机二次验证**分支 |
| 关键细节 | UA 伪装成 `Dalvik/... APP/xiaomi.wearable`，注释明确：**服务端按 UA 签发不同 ssecurity，Dalvik UA 才会得到 `hlth.io.mi.com` 可用的 ssecurity** |
| 拉取 | `GET /app/v1/data/get_fitness_data_by_watermark`（**水印型增量**，与 `get_fitness_data_by_time` 并列） |
| 订阅 | 需要更新 `serviceToken` 时由 `update_service_token()` 注入 |
| 短板 | 只服务 HA，无存储、无历史、无 MCP、无 UI 自由度 |
| 许可证 | **MIT**（Copyright 2026 batareya16） |

### 1.4 `shkyyy18/mi_fitness_data_bridge`

| 项 | 内容 |
| --- | --- |
| 定位 | 导出与本地保存（CSV/JSON/SQLite）+ 本机 **stdio** MCP；`mi_fitness_mcp` 命名空间兼容层 |
| 语言/栈 | Python 3.11+，与 1.1 同源分叉 |
| 新增能力 | ① **运动明细 FDS 协议**：`/healthapp/service/gen_download_url` 取预签名地址，AES-CBC 解密（IV `1234567887654321`），解析秒级样本（fileType=0）与 GPS 轨迹（fileType=2）；② 睡眠 `daily_report` 聚合接口 `get_aggregated_fitness_data_by_time`；③ `resting_heart_rate` 独立 key；④ 步数按分钟切片取大值去重（双设备防重复计步） |
| 短板 | 明确**不提供** Web UI、扫码登录、HTTP MCP；stdio only |
| 许可证 | **AGPL-3.0-only**（新代码）；2026-08-03 之前的版本为 MIT，`LICENSE` 中保留上游 MIT 全文 |

### 1.5 `ilyasaftr/better-mi-fitness-sync`

| 项 | 内容 |
| --- | --- |
| 定位 | Android/iOS 原生 App，把小米数据写入 Health Connect / Apple Health |
| 语言/栈 | Kotlin Multiplatform + Compose Multiplatform + Ktor |
| 认证 | 最完整的 `MiAuth`（1107 行）：密码登录、OTP 交接、**浏览器 STS 回调 URL 粘贴**、设备 ID Cookie 注入、passToken 轮换 |
| 协议 | `MiCloudSigner`、`SkippedRC4`、`FdsAes`、`FdsKeys`、`SportGpsBinary`、`SportRecordBinary` —— 加密与二进制解析都有**跨实现一致性测试**（`CryptoParityTest`） |
| 短板 | 是 App 不是服务端；无法承载 Web UI / MCP |
| 许可证 | **MIT** |

---

## 2. 功能对照表

图例：● 完整实现　◐ 部分/受限　○ 未提供

| 能力 | mi-fitness-mcp-cn | mi-health-mcp | MiFitnessHass | mi_fitness_data_bridge | better-mi-fitness-sync |
| --- | --- | --- | --- | --- | --- |
| 扫码登录 | ○ | ● | ○ | ○ | ◐（浏览器回调） |
| 账号密码登录 | ○ | ○ | ●（含验证码/2FA） | ○ | ●（含 OTP） |
| passToken 续期 | ● | ● | ● | ● | ● |
| 凭据加密 | ● keyring | ● Fernet | ◐ HA config entry | ● keyring | ● 系统 Keychain/Keystore |
| 步数 / 距离 / 卡路里 | ● | ● | ● | ● | ● |
| 心率（逐样本） | ● | ● | ● | ● | ● |
| 静息心率 | ◐（min bpm 推导） | ◐ | ● | ●（独立 key） | ● |
| 睡眠 + 阶段 | ● | ● | ● | ● + 日报聚合 | ● |
| 血氧 | ● | ● | ● | ● | ● |
| 压力 | ● | ● | ● | ● | ● |
| 运动记录 | ● | ● | ◐ | ● | ● |
| 运动秒级明细 / GPS | ○ | ○ | ○ | ● | ● |
| 体重 / BMI / 体脂 / 体成分 | ● | ● | ◐ | ● | ● |
| 异常心跳 | ● | ● | ○ | ● | ◐ |
| 原始数据留存 | ◐（配置开关） | ◐ | ○ | ● | ○ |
| 增量同步 | ● 游标 | ● 游标 | ● 水印 | ● 游标+水印 | ● 水印 |
| 断点续传 | ● 分块 | ◐ 任务重入队 | ○ | ◐ | ○ |
| 定时调度 | ○ | ● | ● HA 轮询 | ○ | ● WorkManager |
| 限流退避 | ● | ● | ◐ | ● | ◐ |
| REST API | ◐ 可选 | ● | ○ | ○ | ○ |
| MCP | ● stdio/HTTP | ● Streamable HTTP | ○ | ● stdio | ○ |
| Web UI | ◐ 原生 JS | ● React+ECharts | ◐ HA 卡片 | ○ | ● 原生 App |
| Docker | ○ | ● | ○ | ○ | ○ |
| 许可证 | MIT | MIT | MIT | **AGPL-3.0** | MIT |

---

## 3. 许可证与代码复用边界

| 仓库 | 许可证 | 能否复制代码进 Mi Health Pro |
| --- | --- | --- |
| mi-fitness-mcp-cn | MIT | ✅ 可以，保留版权与许可声明 |
| mi-health-mcp | MIT | ✅ 可以，保留版权与许可声明 |
| MiFitnessHass | MIT | ✅ 可以，保留版权与许可声明 |
| mi_fitness_data_bridge | **AGPL-3.0-only** | ❌ **不复用**。AGPL 的网络条款要求任何通过网络提供服务的衍生作品整体以 AGPL 开源，与本项目的分发方式冲突 |
| better-mi-fitness-sync | MIT | ✅ 可以（含 FDS/GPS 解析，均有 MIT 版权头） |

**执行决定：**

1. 本项目的认证、签名、云端拉取、映射、同步、查询、MCP 全部**独立实现**，以 MIT 仓库的实现细节作为协议事实来源，不逐行搬运。
2. 需要 FDS / GPS 明细时，从 **better-mi-fitness-sync（MIT）** 的 `miclient` 派生，而不是从 AGPL 仓库派生。
3. 本项目采用 **MIT**，`THIRD_PARTY_NOTICES.md` 逐项列出参考仓库与版权人。
4. `_research/` 是只读快照，加入 `.gitignore`，不随项目分发。

---

## 4. 协议事实清单（实现依据）

```
登录      GET  https://account.xiaomi.com/pass/serviceLogin?_json=true&sid=miothealth
              Cookie: userId=<uid>; passToken=<token>
           → 响应体去掉 "&&&START&&&" 后为 JSON：userId / passToken / ssecurity / location
          GET  <location>  → Set-Cookie 汇总（serviceToken 等）

扫码      GET  https://account.xiaomi.com/longPolling/loginUrl?_qrsize=480&sid=miothealth
              &callback=https://sts-hlth.io.mi.com/healthapp/sts&_locale=zh_CN
           → { lp, loginUrl, timeout }
          轮询 GET <lp> → 未确认时返回非 0 / 无 userId；确认后 code=0 + userId + passToken

数据      POST https://hlth.io.mi.com/app/v1/data/get_fitness_data_by_time
              data={"start_time":<unix>,"end_time":<unix>,"key":"steps"[,"next_key":...]}
           → result.data_list[] { time, zone_offset, zone_name, sid, key, value(JSON 字符串) }
             result.has_more / next_key

运动      POST https://hlth.io.mi.com/app/v1/data/get_sport_records_by_time
              data={"start_time":...,"end_time":...,"limit":50[,"next_key":...]}
           → result.sport_records[]

水印      GET  https://{region}.hlth.io.mi.com/app/v1/data/get_fitness_data_by_watermark
              （MiFitnessHass 使用的增量入口，本项目作为可选增量通道保留设计位）

时间      中国区按 UTC+8 解释 start/end 日期；记录时间戳按记录自带 zone_offset 还原
```

**值字段映射（来自上游 `value` JSON，字段名因设备/固件略有差异，需容错）：**

| 类型 | 主要字段 |
| --- | --- |
| steps | `steps`, `distance`, `calories` |
| calories | `calories` |
| heart_rate | `bpm`, `type`（0 被动 / 非 0 主动） |
| resting_heart_rate | `bpm`, `date_time` |
| sleep | `bedtime`/`device_bedtime`/`bed_timestamp`, `wake_up_time`/`device_wake_up_time`/`out_bed_timestamp`, `duration`, `awake_duration`, `score`, `is_nap`, `items[]{start_time,end_time,state}` |
| sleep state | 1→deep, 2→light, 3→light, 4→awake, 5→rem |
| weight | `weight`, `bmi`, `body_fat_rate`, `muscle_rate`(百分比), `moisture_rate`, `bone_mass`, `visceral_fat`, `basal_metabolism`, `body_age` |
| spo2 | `spo2` 或 `value` |
| stress | `stress` 或 `score` 或 `value`；等级 <30 low / <60 medium / ≥60 high |
| abnormal_heart_beat | 起止时间与持续秒数 |

> 说明：以上字段名来自五个仓库的一致实现，属于**对私有接口的经验性适配**，不是官方文档。本项目对每个字段都做存在性与类型容错，缺失即跳过该条并计数，绝不以 0 填充伪造。

---

## 5. 从上游继承的设计取舍

**保留：**
- 一个 `DataAdapter` 抽象 + 一个中国区实现，禁止出现第二套认证。
- 声明式表规格驱动 DDL / UPSERT / 索引（1.1 的做法，可靠且易测）。
- 分块同步 + 块成功才推进游标（1.1）。
- 任务队列表 + 启动时回收 `running` 任务（1.2）。
- `data_as_of` / `stale` 显式新鲜度（1.2）。
- Fernet 加密 + 主密钥只在环境变量（1.2）。
- 分页游标循环检测（1.1 / 1.4）。
- 429 退避 + 冷却窗口（1.1）。

**改进（上游共同缺陷）：**
1. 上游都没有"每种类型的独立调度间隔 + 全局限流预算"的组合。本项目加令牌桶，保证 5 分钟节奏下总请求量仍低于上游会触发风控的水平。
2. 上游的"增量"普遍是"游标日回看"，但**没有把原始响应存下来**（1.4 有 raw 但其它没有）。本项目 `raw_records` 表按 `(user_id, data_type, source_key)` 幂等留存原始 JSON。
3. 上游 UI 均未明确"最后更新时间"与"数据归属日期"的区分。本项目首页强制展示 `last_synced_at`、每类数据的 `data_as_of` 与 `stale` 标记。
4. 上游同步与 API 同进程（1.2 worker 除外但共享同步锁）。本项目 worker 独立进程/容器，通过 SQLite WAL + 任务队列解耦，API 永不阻塞。
