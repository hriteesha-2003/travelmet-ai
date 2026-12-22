"""Weather (§10.2): a forecast or typical weather for every trip day → `weather`.

Never fails the job: the adapter marks any day it cannot fill as unavailable, and
the plan goes on without weather hints for that day (§17 "Weather unavailable").
"""

from collections import Counter

from langgraph.runtime import Runtime

from app.integrations.weather import WeatherResult
from app.planning.deps import PlanDeps, step
from app.planning.state import PlanState

NODE = "fetch_weather"


async def fetch_weather(state: PlanState, runtime: Runtime[PlanDeps]) -> PlanState:
    deps = runtime.context
    context = state["context"]
    services = deps.services
    async with step(deps, NODE, "Checking available weather"):  # §S6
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
    """The planning screen's wording (§S6): "Forecast for {n} days" or "Typical
    weather for these dates", and what is missing."""
    forecast, typical, missing = counts["forecast"], counts["historical"], counts["unavailable"]
    if missing == len(weather.days):
        return "Weather unavailable"
    if forecast:
        parts = [f"Forecast for {_days(forecast)}"]
        if typical:
            parts.append(f"typical weather for {_days(typical)}")
    else:
        parts = ["Typical weather for these dates"]
    if missing:
        parts.append(f"no weather for {_days(missing)}")
    return ", ".join(parts)


def _days(n: int) -> str:
    return f"{n} {'day' if n == 1 else 'days'}"
