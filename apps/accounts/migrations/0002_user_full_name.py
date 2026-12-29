from django.db import migrations, models


def join_names(apps, schema_editor):
    User = apps.get_model("accounts", "User")
    users = User.objects.using(schema_editor.connection.alias)
    for user in users.exclude(first_name="", last_name="").iterator():
        user.full_name = f"{user.first_name} {user.last_name}".strip()
        user.save(update_fields=["full_name"])


def split_names(apps, schema_editor):
    """Going back, the whole name lands in first_name: it cannot be split."""
    User = apps.get_model("accounts", "User")
    users = User.objects.using(schema_editor.connection.alias)
    for user in users.exclude(full_name="").iterator():
        user.first_name = user.full_name[:150]
        user.save(update_fields=["first_name"])


class Migration(migrations.Migration):

    dependencies = [("accounts", "0001_initial")]

    operations = [
        migrations.AddField(
            model_name="user",
            name="full_name",
            field=models.CharField(blank=True, max_length=301, verbose_name="full name"),
        ),
        migrations.RunPython(join_names, split_names),
        migrations.RemoveField(model_name="user", name="first_name"),
        migrations.RemoveField(model_name="user", name="last_name"),
    ]
