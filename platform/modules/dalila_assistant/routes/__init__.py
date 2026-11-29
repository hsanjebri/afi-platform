"""dalila_assistant routes: one file per route family, each exposing `DEFINITIONS: dict[RouteName, RouteDefinition]`."""
from importlib import import_module

from modules.dalila_assistant.models import RouteName
from modules.dalila_assistant.routes.base import RouteDefinition

ROUTE_MODULES: dict[str, str] = {
    "find_land": "find_land",
    "guided_choice": "find_land",
    "zone_facts": "places",
    "lot_facts": "places",
    "compare_lots": "places",
    "next_lot": "places",
    "activity": "activity",
    "equipment": "equipment",
    "knowledge": "knowledge",
    "incentives": "incentives",
    "study": "study",
}


def definition(route: RouteName) -> RouteDefinition:
    """The definition of a route; its module is imported on first use."""
    module = import_module(f"modules.dalila_assistant.routes.{ROUTE_MODULES[route]}")
    return module.DEFINITIONS[route]
