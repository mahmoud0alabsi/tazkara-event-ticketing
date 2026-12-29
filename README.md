# tazkara-event-ticketing

Django 5.2 LTS and Django REST Framework on Python 3.13, with SQLite.

## Requirements

[uv](https://docs.astral.sh/uv/). It installs Python 3.13 if you don't have it.

## Getting started

Run these from the repository root:

```sh
uv sync                                    # install dependencies
uv run python scripts/create_env.py        # create .env with a random SECRET_KEY
uv run python manage.py migrate            # create the database
uv run python manage.py createsuperuser    # log in with an email address
uv run python manage.py runserver
```

- Health check: <http://127.0.0.1:8000/api/v1/health/> returns `{"status": "ok"}`
- Admin panel: <http://127.0.0.1:8000/admin/>

Email addresses are not case-sensitive and are stored in lowercase.

## Configuration

Settings come from environment variables, or from `.env`. Variables already set
in the environment take precedence.

| Variable | Required | Default | Meaning |
| --- | --- | --- | --- |
| `SECRET_KEY` | yes | none | Django secret key. Use a different one in each environment. |
| `DATABASE_URL` | yes | none | For example `sqlite:///db.sqlite3`. |
| `DEBUG` | no | `false` | `.env.example` turns it on for local development. |
| `ALLOWED_HOSTS` | no | empty | Comma-separated host names. |

The script never overwrites an existing `.env`. Changing `SECRET_KEY` on a
running site signs everyone out and invalidates password reset links.

## Tests

```sh
uv run pytest
```

No `.env` file or running services are needed.
