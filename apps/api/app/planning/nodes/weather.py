"""Weather (§10.2): a forecast or typical weather for every trip day → `weather`.

Never fails the job: the adapter marks any day it cannot fill as unavailable, and
the plan goes on without weather hints for that day (§17 "Weather unavailable").
"""

from collections import Counter

from langgraph.runtime import Runtime

from app.integrations.weather import WeatherResult
from app.planning.deps import PlanDeps, step
from app.planning.state import PlanState

NODE = "check_weather"


async def check_weather(state: PlanState, runtime: Runtime[PlanDeps]) -> PlanState:
    deps = runtime.context
    context = state["context"]
    services = deps.services
    async with step(deps, NODE, "Checking the weather"):
        weather = await services.weather.for_dates(
            context.search.lat,
            context.search.lon,
            tz=context.tz,
            start=context.dates[0],
            end=context.dates[-1],
            now=services.clock(),
        )
    counts: Counter[str] = Counter(day.source.status for day in weather.days)
    await deps.job.progress.node(
        "completed",
        NODE,
        summary(weather, counts),
        {
            "forecast": counts["forecast"],
            "historical": counts["historical"],
            "unavailable": counts["unavailable"],
        },
    )
    return {"weather": weather}


def summary(weather: WeatherResult, counts: Counter[str]) -> str:
    if counts["unavailable"] == len(weather.days):
        return "Weather is unavailable for these dates"
    parts = [
        f"a forecast for {_days(counts['forecast'])}" if counts["forecast"] else "",
        f"typical weather for {_days(counts['historical'])}" if counts["historical"] else "",
        f"nothing for {_days(counts['unavailable'])}" if counts["unavailable"] else "",
    ]
    return "Weather: " + ", ".join(p for p in parts if p)


def _days(n: int) -> str:
    return f"{n} {'day' if n == 1 else 'days'}"
