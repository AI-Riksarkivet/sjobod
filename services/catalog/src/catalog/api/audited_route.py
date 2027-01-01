"""The route a request came through, named on every audit record it makes (`audit.route`).

Several routes ask one relation, so the relation alone does not say what was attempted. The record carries the route's
template, since the path as sent holds the caller's names.
"""

from fastapi import Request
from fastapi.routing import APIRoute

from lakehouse.governed.audit import serving_route


__all__ = ["door_of", "name_the_door"]


def door_of(request: Request) -> str | None:
    """The request's method and its route's path template, or `None` before it is routed."""
    route = request.scope.get("route")
    return f"{request.method} {route.path_format}" if isinstance(route, APIRoute) else None


async def name_the_door(request: Request) -> None:
    """Name the request's route on every audit record made after this.

    Must stay the router's first dependency, or an authorization verdict names no route. Must stay a coroutine: the
    name is a context variable, and only the request's own task passes its context on to the handler. Authentication
    runs before routing, so its record names none.
    """
    if (door := door_of(request)) is not None:
        serving_route(door)
