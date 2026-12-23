"""MCP server exposing the shared query layer over Streamable HTTP.

The tools are deliberately thin: they call ``QueryService`` exactly like the REST
routes do, so an answer given to Claude matches what the web UI shows.
"""

from __future__ import annotations

from typing import Any

from .config import Settings
from .db import Database
from .services.query import QueryService
from .services.sync import DATA_TYPES, SyncEngine

INSTRUCTIONS = (
    "Xiaomi Mi Fitness (China) health data stored locally. "
    "Every response carries meta.data_as_of (the newest record returned), "
    "meta.last_synced_at (last successful cloud sync) and meta.stale. "
    "Never present historical data as real-time. "
    "trigger_sync only enqueues work; poll sync_status for progress."
)


def build_mcp(
    query: QueryService,
    settings: Settings,
    db: Database,
    engine: SyncEngine | None = None,
):
    from mcp.server.fastmcp import FastMCP

    security = None
    try:
        from mcp.server.transport_security import TransportSecuritySettings

        hosts = settings.allowed_hosts
        if hosts and "*" not in hosts:
            # Accept both "host" and "host:port" spellings.
            expanded: list[str] = []
            for host in hosts:
                expanded.append(host)
                if ":" not in host:
                    expanded.append(f"{host}:*")
            security = TransportSecuritySettings(allowed_hosts=expanded)
        else:
            # Host validation is already done by the API middleware
            # (MIHP_ALLOWED_HOSTS); don't reject container / LAN hostnames here.
            security = TransportSecuritySettings(enable_dns_rebinding_protection=False)
    except Exception:  # noqa: BLE001 - older SDKs have no such module
        security = None

    options: dict[str, Any] = {"instructions": INSTRUCTIONS, "streamable_http_path": "/"}
    if security is not None:
        options["transport_security"] = security
    try:
        mcp = FastMCP("mi-health-pro", **options)
    except TypeError:  # older SDK without one of the kwargs
        fallback: dict[str, Any] = {"instructions": INSTRUCTIONS}
        if security is not None:
            fallback["transport_security"] = security
        try:
            mcp = FastMCP("mi-health-pro", **fallback)
        except TypeError:
            mcp = FastMCP("mi-health-pro", instructions=INSTRUCTIONS)

    @mcp.tool()
    def health_overview(day: str | None = None) -> dict:
        """今日健康概览：活动、心率、睡眠、血氧、压力、运动、体重。

        day 格式 YYYY-MM-DD，缺省为今天。返回 meta.last_synced_at 与 meta.stale，
        请如实向用户说明数据的新鲜度。
        """
        return query.overview(day)

    @mcp.tool()
    def daily_steps(start_date: str, end_date: str) -> dict:
        """按天查询步数、距离、活动卡路里。日期格式 YYYY-MM-DD。"""
        return query.daily(start_date, end_date)

    @mcp.tool()
    def activity_minutes(date: str) -> dict:
        """查询某一天逐分钟的步数、距离（米）、卡路里。日期格式 YYYY-MM-DD。
        只返回上游有数据的分钟，缺失的分钟表示没有数据而不是 0。"""
        return query.activity_minutes(date)

    @mcp.tool()
    def heart_rate(
        start_date: str,
        end_date: str,
        sample_type: str | None = None,
        limit: int | None = None,
    ) -> dict:
        """查询心率样本。sample_type 可选 resting / active / passive；limit 取最近 N 条。"""
        return query.heart_rate(start_date, end_date, sample_type, limit)

    @mcp.tool()
    def sleep(start_date: str, end_date: str, include_naps: bool = True) -> dict:
        """查询睡眠会话与睡眠规律统计。

        每个会话含：stages（各阶段分钟数）、segments（逐段睡眠曲线，
        start_at/end_at/stage，stage 为 deep/light/rem/awake），以及 details
        （上游原样字段：睡眠心率 min/avg/max_hr、HRV、血氧、呼吸率 avg_breath、
        sleep_efficiency、awake_count 等，随设备不同而有无）。"""
        return query.sleep(start_date, end_date, include_naps)

    @mcp.tool()
    def spo2(start_date: str, end_date: str, limit: int | None = None) -> dict:
        """查询血氧饱和度样本与每日均值。limit 只限制最近样本数，统计覆盖完整区间。"""
        return query.spo2(start_date, end_date, limit)

    @mcp.tool()
    def stress(start_date: str, end_date: str, limit: int | None = None) -> dict:
        """查询压力分数与等级分布。limit 只限制最近样本数，统计覆盖完整区间。"""
        return query.stress(start_date, end_date, limit)

    @mcp.tool()
    def workouts(start_date: str, end_date: str) -> dict:
        """查询运动记录列表与汇总（时长、距离、卡路里、心率）。"""
        return query.workouts(start_date, end_date)

    @mcp.tool()
    def workout_detail(workout_id: str, every_seconds: int = 10) -> dict:
        """查询单次运动的逐秒明细与 GPS 轨迹。workout_id 取自 workouts 返回的 id。
        every_seconds 为抽样间隔（默认每 10 秒一个点，1 为全部逐秒数据）。
        samples 含 heart_rate、calorie_tick 以及 fields（记录文件里全部维度的原值，
        键为维度编号，5=心率，2=卡路里计数）；track 含经纬度、海拔、速度、精度。"""
        result = query.workout_detail(workout_id, every_seconds)
        return result or {"status": "error", "error": "workout not found"}

    @mcp.tool()
    def body_measurements(start_date: str, end_date: str) -> dict:
        """查询体重、BMI、体脂率与身体成分测量记录。"""
        return query.body(start_date, end_date)

    @mcp.tool()
    def trends(metric: str, start_date: str, end_date: str, granularity: str = "day") -> dict:
        """趋势序列。metric: steps, distance_km, active_kcal, sleep_minutes,
        workout_minutes, workout_kcal, resting_hr, avg_hr, spo2, stress,
        weight_kg, bmi, body_fat_pct。granularity: day/week/month。"""
        return query.trends(metric, start_date, end_date, granularity)

    @mcp.tool()
    def sync_status() -> dict:
        """同步状态：每种数据的游标、最近成功时间、失败原因与任务队列。"""
        return query.status()

    @mcp.tool()
    def trigger_sync(
        data_types: list[str] | None = None,
        mode: str = "incremental",
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> dict:
        """手动触发同步（仅入队，不阻塞）。mode: incremental / backfill / full。"""
        from .mcp_context import current_scopes

        if settings.require_auth and not ({"sync", "admin"} & current_scopes()):
            return {
                "status": "error",
                "error": "此 API Key 缺少 sync 权限",
                "meta": {"required_scope": "sync"},
            }
        if engine is None:
            return {"status": "error", "error": "worker 未装配，无法入队"}
        creds = query.auth.stored_credentials()
        if creds is None:
            return {"status": "error", "error": "尚未登录小米账号"}
        try:
            jobs = engine.enqueue(
                creds["user_id"],
                data_types,
                mode=mode,
                start_date=start_date,
                end_date=end_date,
                priority=10,
            )
        except ValueError as exc:
            return {"status": "error", "error": str(exc)}
        return {
            "status": "ok",
            "data": {"enqueued": jobs, "data_types": data_types or list(DATA_TYPES)},
            "meta": {"note": "已入队，worker 会异步执行"},
        }

    @mcp.tool()
    def data_coverage() -> dict:
        """本地数据库覆盖情况：每种数据类型的行数与首末时间。"""
        return query.coverage()

    return mcp


def mcp_asgi(mcp) -> Any:
    if hasattr(mcp, "streamable_http_app"):
        return mcp.streamable_http_app()
    return mcp.sse_app()


