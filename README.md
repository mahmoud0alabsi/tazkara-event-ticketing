# tazkara-event-ticketing

Event ticketing API built with Django and Django REST Framework.

## Requirements

[uv](https://docs.astral.sh/uv/). It installs Python 3.13 if you don't have it.

## Setup

Run all commands from the repository root.

1. Install dependencies:

   ```sh
   uv sync
   ```

2. Create your `.env` file:

   ```sh
   cp .env.example .env
   ```

   Generate a secret key and put it after `SECRET_KEY=` in `.env`:

   ```sh
   uv run python -c "import secrets; print(secrets.token_urlsafe(50))"
   ```

3. Create the database:

   ```sh
   uv run manage.py migrate
   ```

4. Create an admin user. You log in with the email address.

   ```sh
   uv run manage.py createsuperuser
   ```

5. Start the development server:

   ```sh
   uv run manage.py runserver
   ```

- Health check: <http://127.0.0.1:8000/api/v1/health/> returns `{"status": "ok"}`.
- Admin: <http://127.0.0.1:8000/admin/>. The development server serves its styling only when `DEBUG=true`.

## Configuration

| Variable | Required | Default | Notes |
| --- | --- | --- | --- |
| `SECRET_KEY` | yes | | A blank value is rejected. |
| `DATABASE_URL` | yes | | For example `sqlite:///db.sqlite3`. A blank value is rejected. A SQLite file path needs three slashes, and a relative one starts at the repository root. |
| `DEBUG` | no | `false` | Never enable in production. |
| `ALLOWED_HOSTS` | no | empty | Comma separated. |
| `SECURE_COOKIES` | no | `true` | Sends session and CSRF cookies over HTTPS only. Set `false` only for local HTTP. A blank value means `true`; an unrecognised one is rejected. |
| `READ_DOT_ENV` | no | `true` | `false` ignores `.env`. |

Real environment variables win over `.env`.

## Deployment

Not covered yet. The deployment task still has to set up the HTTPS redirect
(`SECURE_SSL_REDIRECT`) and HSTS (`SECURE_HSTS_SECONDS`), which depend on the
proxy setup, and the serving of static files.

## Tests

```sh
uv run pytest
```

No `.env` file or running services are needed.

## Layout

- `config/`: settings, URLs, ASGI and WSGI
- `apps/core/`: shared code and the health endpoint
- `apps/accounts/`: the custom user model (email login, stored in lowercase)
- `tests/`: the test suite
