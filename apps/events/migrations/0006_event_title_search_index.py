from django.db import migrations

# The title search is UPPER(title::text) LIKE UPPER('%text%') on PostgreSQL. Only a
# trigram index serves that, and SQLite has none.
CREATE = (
    "CREATE EXTENSION IF NOT EXISTS pg_trgm",
    "CREATE INDEX events_event_title_trgm ON events_event "
    "USING gin (UPPER(title::text) gin_trgm_ops)",
)
# The extension stays: something else in the database may use it.
DROP = ("DROP INDEX IF EXISTS events_event_title_trgm",)


def run_on_postgresql(statements):
    def run(apps, schema_editor):
        if schema_editor.connection.vendor == "postgresql":
            for statement in statements:
                schema_editor.execute(statement)

    return run


class Migration(migrations.Migration):
    dependencies = [
        ("events", "0005_event_filter_indexes"),
    ]

    operations = [
        migrations.RunPython(run_on_postgresql(CREATE), run_on_postgresql(DROP)),
    ]
