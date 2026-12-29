"""Request bodies held to the fields their door defines (ADR 0243).

The spec's generated models drop a field they do not know, so an update with a misspelt `predicate` would change every row
and answer 200.
"""

from collections.abc import Mapping
from functools import cache
from typing import Any

from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, TypeAdapter, ValidationError


__all__ = ["read_strictly", "refuse_undefined_fields"]


@cache
def _reader_of(body_type: type[Any]) -> TypeAdapter[Any]:
    """What reads a body as `body_type`, built once per type since building one is slow."""
    return TypeAdapter(body_type)


def _unreadable(exc: ValidationError) -> RequestValidationError:
    """`exc` as FastAPI reports a body it cannot read, which is answered 400 with every field at fault."""
    return RequestValidationError([{**error, "loc": ("body", *error["loc"])} for error in exc.errors(include_url=False, include_input=False)])


def refuse_undefined_fields(body: object, body_type: type[Any]) -> None:
    """Refuse `body` when it holds a field that `body_type`, or a model inside it, does not define.

    A body that is wrong in other ways only is left to the endpoint's own validation.

    Raises:
        RequestValidationError: The body holds such a field.
    """
    try:
        _reader_of(body_type).validate_python(body, extra="forbid")
    except ValidationError as exc:
        refusal = _unreadable(exc)
        if any(error["type"] == "extra_forbidden" for error in refusal.errors()):
            raise refusal from exc


def read_strictly[Model: BaseModel](model: type[Model], fields: Mapping[str, object]) -> Model:
    """`fields` as `model`, for an endpoint that reads its body itself.

    Raises:
        RequestValidationError: A field is not the model's, or holds a value the model does not take.
    """
    try:
        return model.model_validate(fields, extra="forbid")
    except ValidationError as exc:
        raise _unreadable(exc) from exc
