"""Adapter for `SCHEDULE` resources."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

if TYPE_CHECKING:
    from skaal.resources import BoundResource
    from skaal.runtime.local.runtime import LocalRuntime


def register(runtime: LocalRuntime, bound: BoundResource, target: Any) -> None:
    if target is None:
        return
    if bound.backend != "apscheduler":
        from skaal.errors import RuntimeAdapterMissing

        raise RuntimeAdapterMissing(f"schedule/{bound.backend}")

    runtime.state.schedules.append((bound, target))

    if runtime.state.scheduler_started:
        return
    runtime.state.scheduler_started = True

    async def _startup() -> None:
        from skaal._optional import SkaalExtra, optional_import
        from skaal.schedule import Cron, Every

        asyncio_mod = optional_import(
            "apscheduler.schedulers.asyncio",
            extra=SkaalExtra.RUNTIME,
            feature="local schedule adapter",
        )
        cron_mod = optional_import(
            "apscheduler.triggers.cron",
            extra=SkaalExtra.RUNTIME,
            feature="local schedule adapter",
        )
        interval_mod = optional_import(
            "apscheduler.triggers.interval",
            extra=SkaalExtra.RUNTIME,
            feature="local schedule adapter",
        )

        sched: Any = asyncio_mod.AsyncIOScheduler()
        for resource, fn in runtime.state.schedules:
            overrides = resource.resource.overrides
            trigger = overrides.trigger
            timezone: str = overrides.schedule_timezone or "UTC"
            aps_trigger: Any
            if isinstance(trigger, Every):
                aps_trigger = interval_mod.IntervalTrigger(
                    seconds=int(trigger.seconds), timezone=timezone
                )
            elif isinstance(trigger, Cron):
                aps_trigger = cast(Any, cron_mod.CronTrigger).from_crontab(
                    trigger.expression, timezone=timezone
                )
            else:
                continue
            cast(Any, sched).add_job(fn, trigger=aps_trigger, id=resource.resource.id)
        sched.start()
        runtime.state.scheduler = sched

    async def _shutdown() -> None:
        sched: Any = runtime.state.scheduler
        if sched is not None:
            sched.shutdown(wait=False)

    runtime.add_startup_hook(_startup)
    runtime.add_shutdown_hook(_shutdown)
