# tazkara-event-ticketing

Django 5.2 LTS and Django REST Framework on Python 3.13, with PostgreSQL, Redis
and Celery in Docker Compose. Outside Docker it uses SQLite.

## Run with Docker

Needs Docker with Compose. From the repository root:

```sh
cp .env.example .env    # only if you have no .env yet
docker compose up
```

This starts `web`, `db` (PostgreSQL), `redis`, `worker` (Celery) and `beat`
(Celery scheduler), and applies migrations. It is for local development only.

If you have [uv](https://docs.astral.sh/uv/), create `.env` with
`uv run python scripts/create_env.py` instead, which generates a random
`SECRET_KEY`. With a blank key, Compose uses a fixed, public fallback that must
never be used for a deployment.

An `.env` created before Docker support needs the three `POSTGRES_*` lines from
`.env.example`.

| Task | Command |
| --- | --- |
| Start in the background | `docker compose up -d` |
| Rebuild after changing code or dependencies | `docker compose up --build` |
| Stop, keeping the data | `docker compose down` |
| Stop and **delete the database** | `docker compose down --volumes` |
| Apply migrations | `docker compose exec web python manage.py migrate` |
| Create a superuser | `docker compose exec web python manage.py createsuperuser` |
| View logs | `docker compose logs -f` (or add a service name, such as `worker`) |

The code is copied into the image, so changes need a rebuild.

To check that the worker runs, open a shell with
`docker compose exec web python manage.py shell`, then:

```python
from apps.core.tasks import ping

ping.delay().get(timeout=10)  # 'pong'
```

## Run without Docker

Needs [uv](https://docs.astral.sh/uv/). It installs Python 3.13 if you don't
have it.

```sh
uv sync                                    # install dependencies
uv run python scripts/create_env.py        # create .env with a random SECRET_KEY
uv run python manage.py migrate            # create the database
uv run python manage.py createsuperuser    # log in with an email address
uv run python manage.py runserver
```

Redis must be running at `REDIS_URL`. Without it the health check returns 503,
and registration, login and password reset fail, because rate limits are counted
there. Docker Compose starts it for you.

Email, such as password resets and staff invitations, is sent by a Celery worker. Start one with
`uv run celery -A config worker`, or set `CELERY_TASK_ALWAYS_EAGER=true` to send
it from the web process during development.

## Using the app

- Health check: <http://127.0.0.1:8000/api/v1/health/> returns
  `{"status": "ok", "database": "ok", "redis": "ok"}`, or 503 with
  `"unavailable"` for whatever is down.
- API docs (Swagger UI): <http://127.0.0.1:8000/api/v1/docs/>
- OpenAPI schema: <http://127.0.0.1:8000/api/v1/schema/>
- Admin panel: <http://127.0.0.1:8000/admin/>

Email addresses are not case-sensitive and are stored in lowercase.

## API

### Schema and docs

The schema is generated from the code. The docs and the schema are public when
`DEBUG` is true. Otherwise only staff can see them: sign in at `/admin/` first.
With `DEBUG` false the project does not yet serve static files, so Swagger UI
needs them served separately.

[`openapi.yaml`](openapi.yaml) is a committed copy of the schema. Never edit it
by hand. After changing the API, regenerate it and commit the result:

```sh
uv run python manage.py spectacular --validate --fail-on-warn --file openapi.yaml --settings=tests.settings
```

The command fails on any schema warning, and the tests fail if the file is out
of date.

### Using the API from a front end

- Build against `openapi.yaml`, or generate a typed client from it. Each
  endpoint has a tag and a stable operation id, such as `health_retrieve`.
- Set the front end's origin in `CORS_ALLOWED_ORIGINS`, for example
  `CORS_ALLOWED_ORIGINS=http://localhost:3000`, then restart the server (with
  Docker, run `docker compose up -d` again). Separate several with commas. An
  origin is the scheme, host and port, with no path or trailing slash.
- CORS applies to `/api/` only, and cookies are not allowed across origins, so a
  front end on another origin cannot use session sign-in.

### Accounts and tokens

All paths are under `/api/v1/auth/` and take JSON.

| Endpoint | Body | Success |
| --- | --- | --- |
| `POST register/` | `email`, `full_name`, `password` | 201 with `id`, `email`, `full_name` |
| `POST login/` | `email`, `password` | 200 with `access`, `refresh` |
| `POST refresh/` | `refresh` | 200 with `access` |
| `POST logout/` | `refresh` | 204 |
| `POST password-reset/` | `email` | 204, whether or not the account exists |
| `POST password-reset/confirm/` | `uid`, `token`, `new_password` | 204 |
| `GET me/` | none | 200 with `id`, `email`, `full_name`, `organizer_status` |

- Send the access token as `Authorization: Bearer <access>`. In Swagger UI,
  paste it under **Authorize**. Session sign-in is not accepted by the API; it is
  only for `/admin/` and the docs.
- A missing or invalid token gives 401. Access tokens last 15 minutes, refresh
  tokens 7 days.
- Logout blacklists the refresh token. Access tokens already issued keep working
  until they expire, up to 15 minutes later.
- Any password change, by reset or in `/admin/`, ends the user's sessions: their
  access and refresh tokens are refused at once.
- The reset email links to `FRONTEND_URL/reset-password?uid=...&token=...`. The
  front end posts both values with the new password. A link works once and
  expires after 1 hour.
- Limits per IP address: login 10 a minute, registration 10 an hour, password
  reset (request and confirm together) 5 an hour. Over the limit gives 429.
- Expired tokens stay in the database until you run
  `uv run python manage.py flushexpiredtokens`. Nothing schedules it yet.

### Organizers

A signed-in user applies to be an organizer, and an admin (any active user with
`is_staff`) approves or rejects the application. All paths are under `/api/v1/`.

| Endpoint | Who | Body | Success |
| --- | --- | --- | --- |
| `POST organizer-application/` | signed in | `organization_name`, `contact_email`, `contact_phone` | 201 with the application |
| `GET organizer-application/` | signed in | none | 200 with your application, 404 if none |
| `GET admin/organizer-applications/?status=` | admin | none | 200, paginated, oldest first |
| `POST admin/organizer-applications/{id}/approve/` | admin | none | 200 with the application |
| `POST admin/organizer-applications/{id}/reject/` | admin | `rejection_reason` | 200 with the application |

- `organizer_status` in `GET auth/me/` is `pending`, `approved` or `rejected`,
  or `null` for a user who never applied. Only `approved` users are organizers.
- A rejected application can be resubmitted, which makes it pending again and
  clears the old decision. Applying while pending or approved gives 409.
- Only a pending application can be decided. Otherwise the answer is 409.
- Applicants see the decision time and rejection reason, not who decided.
- Each decision is emailed to the account's address, not `contact_email`. The
  Celery worker sends it. If it cannot be queued, the decision still stands and
  the error is logged.

In `/admin/`, under **Organizer applications**:

- Select rows and run **Approve selected applications** or **Reject selected
  applications**. Rejecting asks for one reason, used for all selected rows.
  Rows already decided are skipped. Any staff user who can open the list can
  run these.
- Adding, editing and deleting need the usual Django permissions. A new
  application is pending, and only the organization name and contact details can
  be edited.
- A decision cannot be reversed. Deleting the application is the only way to
  withdraw an approval. It removes the record and sends no email.
- A staff user who has decided an application cannot be deleted, only
  deactivated.

### Public events

Anyone can browse events. No account is needed, and a token, even an expired
one, is ignored. All paths are under `/api/v1/`.

| Endpoint | Success |
| --- | --- |
| `GET events/` | 200, paginated, 20 per page, soonest start first |
| `GET events/{id}/` | 200 with the event |

- The list has published events that have not ended, including ones in progress.
- One event can also be opened if it is postponed, cancelled or over. A draft
  gives the same 404 as an unknown id.
- An event has `id`, `title`, `description`, `category` (`id`, `name`), `venue`
  (`id`, `name`, `address`, `city`), `start`, `end`, `status` and
  `ticket_types`.
- A postponed event keeps its old dates until it is published again, so rely on
  `status`.
- A ticket type has `id`, `name`, `price` (in the smallest unit of `currency`),
  `currency`, `sales_start`, `sales_end`, `tickets_left` and `sales_open`.
- `tickets_left` counts the tickets neither sold nor held.
- `sales_open` is true when the event is published, `sales_start` has passed,
  `sales_end` has not, and tickets are left. Use `tickets_left: 0` to recognise a
  sold-out type. Releasing a hold can reopen its sales.
- Both values can be out of date by the time someone buys. Checkout, not built
  yet, must check them again while holding the event's lock.

#### Filtering the list

The list takes these optional query parameters. Every one given must match, and
blank ones are ignored.

| Parameter | Matches |
| --- | --- |
| `city` | The whole city name of the venue, ignoring case |
| `date_from`, `date_to` | Events that start on or between these days (`YYYY-MM-DD`, UTC) |
| `category` | A category id |
| `price_min`, `price_max` | Events with one ticket type priced in this range, limits included |
| `search` | Text anywhere in the title, ignoring case |

- Dates look at the start only, so an event that began before `date_from` is left
  out, even while it is in progress.
- Prices are whole numbers in the smallest unit of `CURRENCY`. Every ticket type
  counts, including sold-out ones and those not on sale.
- An invalid value, such as an unknown category, gives a 400 that names the
  parameter in `fields`.
- On SQLite, ignoring case works for ASCII letters only.

### Events and venues

An approved organizer creates, edits and publishes events. All paths are under
`/api/v1/organizer/`.

| Endpoint | Who | Body | Success |
| --- | --- | --- | --- |
| `GET events/` | organizer, admin | none | 200, paginated, earliest start first |
| `POST events/` | organizer | the event fields | 201 with the event |
| `GET events/{id}/` | owner, admin | none | 200 with the event |
| `PATCH events/{id}/` | owner, admin | any of the event fields | 200 with the event |
| `POST events/{id}/publish/` | owner, admin | `note`, `start`, `end` | 200 with the event |
| `POST events/{id}/postpone/` | owner, admin | `note` | 200 with the event |
| `POST events/{id}/cancel/` | owner, admin | `note` | 200 with the event |
| `GET categories/` | organizer, admin | none | 200, paginated, by name: `id`, `name` |
| `GET venues/` | organizer, admin | none | 200, paginated, by name: `id`, `name`, `address`, `city`, `capacity` |

- The event fields are `title`, `description` (optional), `category` and `venue`
  (ids from the lists above), `start`, `end` and `capacity`. Responses add `id`,
  `organizer` (the owner's user id) and `status`, which cannot be set.
- A new event is a `draft`. Events cannot be deleted yet.
- An organizer sees their own events only. Anyone else's gives 404.
- An admin sees and edits every event, but needs an approved application to
  create one.
- `end` must be after `start`, and `start` must be in the future when the event
  is created.
- `capacity` is at least 1 and at most the venue's capacity.
- Send times with a UTC offset, such as `2027-06-01T20:00:00+02:00`. A time
  without one is refused. Times are stored and returned in UTC.
- If an organizer's approval is withdrawn, their events are kept, but they get
  403 until approved again.

#### Publishing, postponing and cancelling

An event's `status` changes only through these three endpoints. A `PATCH`
ignores it.

| From | Can move to |
| --- | --- |
| `draft` | `published` |
| `published` | `postponed`, `cancelled` |
| `postponed` | `published`, `cancelled` |
| `cancelled` | nothing: it is final |

- Any other move gives 409 and changes nothing.
- Publishing needs a start in the future (400) and at least one ticket type
  (409). These are checked only when publishing.
- `note` is optional, up to 1000 characters.
- A draft can be published with a new `start` or `end`, which are saved.
  Publishing a postponed event requires both, with a different `start`. `PATCH`
  cannot change the dates of a postponed event (400).
- New event dates do not move ticket sales windows. Sales must not end after the
  event does, so to move an event earlier, shorten them first.
- Only a published event sells tickets (`Event.sells_tickets`). Checkout, not
  built yet, must check it while holding the event's lock.
- Each move is recorded with the old and new status, who, when and the note. No
  endpoint shows this history yet. An event or user in it cannot be deleted.
- Refunds and emails to buyers are not built yet.

### Ticket types

What an event sells. All paths are under `/api/v1/organizer/events/{event_pk}/`.

| Endpoint | Who | Body | Success |
| --- | --- | --- | --- |
| `GET ticket-types/` | owner, admin | none | 200, paginated, oldest first |
| `POST ticket-types/` | owner, admin | the ticket type fields | 201 with the ticket type |
| `GET ticket-types/{id}/` | owner, admin | none | 200 with the ticket type |
| `PATCH ticket-types/{id}/` | owner, admin | any of the ticket type fields | 200 with the ticket type |
| `DELETE ticket-types/{id}/` | owner, admin | none | 204 |

- The ticket type fields are `name`, `price`, `quantity`, `sales_start`,
  `sales_end` and `per_person_limit`, all required. Responses add `id`, `event`,
  `sold_count` and `held_count`. The two counts cannot be set.
- `price` is a whole number in the smallest unit of `CURRENCY` (500 is 5.00 usd),
  and at least Stripe's minimum charge, such as 50 for usd. Free tickets are not
  supported.
- `quantity` and `per_person_limit` are at least 1. The quantities of an event's
  ticket types total at most its capacity, and a quantity cannot drop below the
  tickets sold and held.
- `sales_end` is after `sales_start` and not after the event ends. Times need a
  UTC offset.
- An event's capacity cannot be lowered below its ticket total, nor its end
  moved before a ticket type's `sales_end`.
- A ticket type with sold or held tickets cannot be deleted (409).
- Anyone else's event, or a ticket type under another event, gives 404.

### Door staff

The owner of an event, or an admin, chooses who can scan its tickets. All paths
are under `/api/v1/`.

| Endpoint | Who | Body | Success |
| --- | --- | --- | --- |
| `GET organizer/events/{event_pk}/staff/` | owner, admin | none | 200, paginated, oldest first, including revoked ones |
| `POST organizer/events/{event_pk}/staff/` | owner, admin | `email` | 201 with the invitation |
| `POST organizer/events/{event_pk}/staff/{id}/revoke/` | owner, admin | none | 200 with the invitation |
| `POST staff-invitations/accept/` | the invited account | `token` | 200 with the invitation |

- An invitation has `id`, `event`, `email`, `user` (`null` until accepted),
  `invited_by`, `status` (`invited`, `accepted` or `revoked`), `invited_at`,
  `expires_at` and `accepted_at`.
- The invited address is emailed a link to
  `FRONTEND_URL/staff-invitation?token=...`. The front end keeps the token while
  the person signs in, registering first with that address if they have no
  account, then posts it.
- A link works once and expires after 7 days. Only the account with the invited
  address can accept (403 otherwise). An altered, expired, revoked or used link
  gives 400 on `token`.
- Inviting an address again revokes its open invitation, so only the newest link
  works.
- Inviting someone who already accepted gives 409, as does accepting when you are
  already staff there. The owner's own address gives 400.
- Revoking takes effect at once. Revoking twice gives 409.
- Staff rights cover that one event. They do not allow reading or editing it
  through the organizer endpoints.
- If the email cannot be queued, the invitation is still saved and the error is
  logged. Invite the address again to resend.

Admins manage categories and venues in `/admin/`. Venues are shared by all
organizers. A venue's capacity cannot be lowered below that of an event there,
and a user, category or venue with events cannot be deleted.

### Roles and permissions

The rules are in [`apps/core/permissions.py`](apps/core/permissions.py). Roles
come from the user's record in the database, never from the request.

| Role | Who | Rule for a view |
| --- | --- | --- |
| Attendee | every signed-in user | `IsAuthenticated` |
| Organizer | a user with an approved application | `IsApprovedOrganizer` |
| Door staff | accepted an invitation to the event | `IsEventStaff` |
| Admin | any active user with `is_staff` | `IsAdmin` |

- Admins pass every rule, including `IsApprovedOrganizer` without an application.
- `IsEventStaff`, in
  [`apps/events/permissions.py`](apps/events/permissions.py), takes an event. It
  also passes the event's owner while they are an approved organizer. No endpoint
  uses it until ticket scanning is built.
- Every API view sets `permission_classes`, with `AllowAny` for a public one.
- For objects with an owner, subclass `IsOwner` and set `owner_field`. Anyone
  else gets 404. A list view must also filter with the subclass's `scope()`, and
  needs its own test for that.
- Every new route and method needs a row in `MATRIX` in
  [`tests/roles.py`](tests/roles.py), giving the status for `anonymous`,
  `attendee`, `organizer` and `admin`. The tests fail without it.

### Errors

API errors have one shape, the `Error` component in the schema:

```json
{"code": "invalid", "detail": "Invalid input.", "fields": {"items.0.price": ["A valid number is required."]}}
```

`fields` is empty unless `code` is `invalid`. Errors that belong to no field are
under `non_field_errors`. Two responses differ: the health check's 503 is its
status report, and an unknown URL or an unhandled server error returns Django's
HTML page.

## Configuration

Settings come from environment variables, or from `.env`. Variables already set
in the environment take precedence.

| Variable | Required | Default | Meaning |
| --- | --- | --- | --- |
| `SECRET_KEY` | yes | none | Django secret key. Use a different one in each environment. |
| `DATABASE_URL` | no | `sqlite:///db.sqlite3` | Database. Set by Compose in Docker. |
| `REDIS_URL` | no | `redis://localhost:6379/0` | Celery broker, result backend and rate limit counters. Set by Compose in Docker. |
| `CELERY_TASK_ALWAYS_EAGER` | no | `false` | Run tasks in-process, without a worker. Used by tests. |
| `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD` | Docker only | none | PostgreSQL in Compose. |
| `DEBUG` | no | `false` | `.env.example` turns it on for local development. |
| `ALLOWED_HOSTS` | no | empty | Comma-separated host names. |
| `CORS_ALLOWED_ORIGINS` | no | empty | Comma-separated origins of front ends that may call the API. |
| `CURRENCY` | no | `usd` | Currency of ticket prices. One with a Stripe minimum in [`apps/core/currency.py`](apps/core/currency.py); others stop startup. Prices are not converted if it changes. |
| `FRONTEND_URL` | when deployed | `http://localhost:3000` | Base of the links in emails. |
| `NUM_PROXIES` | behind a proxy | `0` | Proxies in front of the app. Wrong values let clients dodge rate limits, or share one. |
| `DEFAULT_FROM_EMAIL` | when deployed | `webmaster@localhost` | Sender of emails. |
| `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_USE_TLS` | when deployed | `localhost`, `587`, `true` | SMTP server, used when `DEBUG` is false. |
| `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD` | if the server needs them | empty | SMTP login. |

A `$` in `.env` is expanded by Compose, so put a value containing one in single
quotes.

The script never overwrites an existing `.env`. Changing `SECRET_KEY` on a
running site signs everyone out, including every token, and invalidates password
reset and staff invitation links. Open invitations must be sent again.

On PostgreSQL, a migration creates the `pg_trgm` extension for the event title
search, so the database user needs `CREATE` permission on the database.

## Tests and checks

CI runs these on every pull request and push to `main`. Run them locally with:

```sh
uv run ruff check
uv run ruff format --check
uv run python manage.py makemigrations --check --settings=tests.settings
uv run pytest
```

No `.env` file or running services are needed. `uv run ruff format` fixes
formatting, and `uv run ruff check --fix` fixes some lint errors.

Tests use an in-memory SQLite database and skip the ones that need real
services. To run everything against PostgreSQL and Redis, as CI does, set both
URLs to servers reachable from your machine:

```sh
TEST_DATABASE_URL=postgres://user:password@localhost:5432/tazkara \
TEST_REDIS_URL=redis://localhost:6379/0 \
uv run pytest
```

The PostgreSQL user must be allowed to create databases, because the tests make
their own. Compose does not publish the `db` and `redis` ports.
