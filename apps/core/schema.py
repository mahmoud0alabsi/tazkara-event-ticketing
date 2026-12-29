"""Additions to the generated OpenAPI schema."""

from drf_spectacular.drainage import warn
from drf_spectacular.utils import OpenApiResponse

ERROR_SCHEMA = {
    "type": "object",
    "description": "The body of an API error.",
    "properties": {
        "code": {
            "type": "string",
            "description": "Machine-readable, such as invalid or not_found.",
        },
        "detail": {"type": "string", "description": "Human-readable message."},
        "fields": {
            "type": "object",
            "description": (
                "Messages for each invalid field, keyed by its path, such as "
                "items.0.price. Empty unless the code is invalid."
            ),
            "additionalProperties": {"type": "array", "items": {"type": "string"}},
        },
    },
    "required": ["code", "detail", "fields"],
}

HTTP_METHODS = {"get", "put", "post", "delete", "options", "head", "patch", "trace"}


def error_response(description):
    """A documented error of an operation, with the shared body."""
    # The Error component is added by add_error_response.
    return OpenApiResponse({"$ref": "#/components/schemas/Error"}, description)


def add_error_response(result, generator, request, public):
    """Make the shared Error component the default response of every operation."""
    schemas = result.setdefault("components", {}).setdefault("schemas", {})
    if schemas.get("Error", ERROR_SCHEMA) != ERROR_SCHEMA:
        warn('The component name "Error" is reserved. Rename the serializer using it.')
    schemas["Error"] = ERROR_SCHEMA
    error_response = {
        "description": "Error",
        "content": {
            "application/json": {"schema": {"$ref": "#/components/schemas/Error"}}
        },
    }
    for path in result["paths"].values():
        for method, operation in path.items():
            if method in HTTP_METHODS:
                operation["responses"].setdefault("default", error_response)
    return result
