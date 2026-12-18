# Track B: weekly series, and the session fields on Activity. Additive only.

import django.core.validators
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


def one_to_five():
    return [django.core.validators.MinValueValidator(1), django.core.validators.MaxValueValidator(5)]


SOURCES = [("manual", "Manual"), ("nusmods", "Nusmods")]


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0006_activity_owner"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="Series",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("device_id", models.CharField(db_index=True, default="", max_length=64)),
                ("name", models.CharField(max_length=120)),
                ("start_time", models.TimeField()),
                ("end_time", models.TimeField()),
                ("recurrence", models.CharField(choices=[("WEEKLY", "Weekly")], default="WEEKLY", max_length=10)),
                ("first_date", models.DateField()),
                ("last_date", models.DateField()),
                ("demand", models.CharField(default="MEDIUM", max_length=6)),
                ("importance", models.PositiveSmallIntegerField(blank=True, null=True, validators=one_to_five())),
                ("urgency", models.PositiveSmallIntegerField(blank=True, null=True, validators=one_to_five())),
                ("commitment", models.PositiveSmallIntegerField(blank=True, null=True, validators=one_to_five())),
                ("source", models.CharField(choices=SOURCES, default="manual", max_length=10)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("owner", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name="series", to=settings.AUTH_USER_MODEL)),
            ],
            options={"verbose_name_plural": "series", "ordering": ["first_date", "start_time"]},
        ),
        migrations.AddField(
            model_name="activity",
            name="series",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name="sessions", to="core.series"),
        ),
        migrations.AddField(
            model_name="activity",
            name="occurrence_index",
            field=models.PositiveSmallIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="activity",
            name="cancelled",
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name="activity",
            name="series_override",
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name="activity",
            name="source",
            field=models.CharField(choices=SOURCES, default="manual", max_length=10),
        ),
    ]
