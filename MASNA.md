# Rules for agents

## Project

Tazkara is an event ticketing API built with Django and DRF. Organizers apply, admins approve them,
organizers sell ticket types for their events, and door staff scan at one event. The front end is a
separate application that uses `openapi.yaml`.

## Architecture

- A rule that changes state, or that the API and the Django admin share, goes in the app's `services.py`.
- A change that checks something and then writes runs in one transaction and locks the row it
  depends on first. Anything about one event locks the event before reading what it checks.
- Queue emails and other tasks with `transaction.on_commit(..., robust=True)`, using a named function.
- Celery tasks take ids or addresses, never tokens or model objects.

## Conventions

- A request that does not fit the current state raises `apps.core.exceptions.Conflict` (409). Emailed
  links are the exception: an altered, expired, revoked or used one always gets the same 400.
- Every operation has `extend_schema` with an `operation_id`, a tag and its error responses.
- Money is a whole number in the smallest unit of `CURRENCY`. Never use floats for money.
- Request times use `OffsetDateTimeField`, and related ids use `IdField` (see `apps/events/serializers.py`).
- Email fields use `LowercaseEmailField`.
- Text that users or admins read in models and forms is wrapped in `gettext_lazy`.
- Read secrets with `os.environ.get`, not `env.str`, which treats a leading `$` as a reference.

## Tests

- A list view that shows owned objects needs a test that another user's rows are left out.
- A new database constraint needs a test that breaks it.
- A test that needs PostgreSQL or Redis is skipped without its URL, as in `tests/test_services.py`.
- No test calls a service outside the test run. Fake it.

## Never

- Do not take a role or an owner from the request body, the query or token claims.
- Do not edit a migration that is already on `main`. A new one is fine.
- Do not change or remove existing lines in `tests/test_api_defaults.py` or `tests/test_settings.py`
  unless the plan says so. Adding tests is fine.
- Do not switch the database or disable the Django admin without asking the owner.
- Do not add a setting that allows every CORS origin.

## Review

Block:

- An endpoint that lets someone read or change another user's object, or that answers 403 where it
  should answer 404 and so reveals that the object exists.
- A check and a write that two requests at once could both pass.
- A token, password or secret that reaches a log, Redis or an API response. The access and refresh
  tokens that sign-in and refresh return to their own user are expected.

Do not raise:

- Deployment hardening of `Dockerfile` and `compose.yaml`: they are for local development only.
