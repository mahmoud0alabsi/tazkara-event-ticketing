# Masna memory
Notes from earlier tasks, given to Masna's agents. Masna adds to this file through its own pull
request. You can edit or delete any line, and a deleted line does not come back.

## Everywhere
- [m1] SECRET_KEY must be read with os.environ.get after read_env, because read_env treats a leading '$' as a variable reference and breaks startup. (review finding, task 21)
- [m3] Owner decided on PostgreSQL in Docker Compose and CI (SQLite only outside Docker) and an enabled Django admin; do not switch database or disable admin without asking the owner. (your plan note, task 21)

## apps/accounts/**
- [m2] User emails are case-insensitive: normalise in the email field's get_prep_value so lookups and writes match. A CheckConstraint alone is not enough. (review finding, task 21)

## tests/**
- [m4] Existing lines in tests/test_api_defaults.py and tests/test_settings.py are guarded: don't change or remove them unless the plan says so, even if the file is named; add new tests instead. (review finding, task 23)

## apps/**
- [m11] JSON 1e999 parses to inf, so an integer PK lookup raises OverflowError past DRF and the project exception handler (500); validate ids as ints before the lookup. (review finding, task 28)

## apps/events/**
- [m12] Event end-after-start and capacity>0 are DB constraints tested in tests/test_events.py via make_event() expecting IntegrityError; keep model and migration constraint names matching. (review finding, task 28)
