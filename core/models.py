import uuid

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

ONE_TO_FIVE = [MinValueValidator(1), MaxValueValidator(5)]


class Activity(models.Model):
    """A task. The API calls tasks "activities"."""

    class Demand(models.TextChoices):
        LOW = "LOW"
        MEDIUM = "MEDIUM"
        HIGH = "HIGH"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    # The phone that made this task (the X-Device-Id header). Each phone only sees its own tasks.
    device_id = models.CharField(max_length=64, db_index=True, default="")
    # The account that owns this task (Track A). Null = a guest task, seen only by device_id's phone.
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.CASCADE, related_name="activities"
    )
    name = models.CharField(max_length=120)
    date = models.DateField()
    start_time = models.TimeField()
    end_time = models.TimeField()
    demand = models.CharField(max_length=6, choices=Demand.choices)
    importance = models.PositiveSmallIntegerField(null=True, blank=True, validators=ONE_TO_FIVE)
    urgency = models.PositiveSmallIntegerField(null=True, blank=True, validators=ONE_TO_FIVE)
    commitment = models.PositiveSmallIntegerField(null=True, blank=True, validators=ONE_TO_FIVE)
    duration_min = models.PositiveIntegerField(null=True, blank=True)
    energy = models.PositiveSmallIntegerField(null=True, blank=True, validators=ONE_TO_FIVE)   # "Effort" on screen
    sensory = models.PositiveSmallIntegerField(null=True, blank=True, validators=ONE_TO_FIVE)  # "Busy-ness" on screen
    completed = models.BooleanField(default=False)
    # Set by "Use this plan" (POST /api/plan/adopt). startTime/endTime stay the task's window.
    planned_start = models.TimeField(null=True, blank=True)
    planned_end = models.TimeField(null=True, blank=True)
    # The Idempotency-Key the app sent when it made this task. A resent create with the same key
    # gives back this task instead of making a second one (DEF-004).
    idempotency_key = models.CharField(max_length=64, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name_plural = "activities"
        ordering = ["date", "start_time"]
        constraints = [
            models.UniqueConstraint(fields=["device_id", "idempotency_key"], name="one_task_per_idempotency_key"),
        ]

    def __str__(self):
        return f"{self.date} {self.start_time:%H:%M} {self.name}"


class Phrase(models.Model):
    """A Talk phrase card."""

    id = models.SlugField(primary_key=True, max_length=40)
    group = models.CharField(max_length=40)   # Help, Talking or Breaks
    icon = models.CharField(max_length=8)     # an emoji
    label = models.CharField(max_length=80)   # the short words on the card
    text = models.CharField(max_length=200)   # the full sentence, shown big and spoken aloud
    order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["order"]

    def __str__(self):
        return self.label
