import uuid

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

ONE_TO_FIVE = [MinValueValidator(1), MaxValueValidator(5)]


class Source(models.TextChoices):
    """Where a task or series came from (Track B/D). Imported rows can be removed as a group."""

    MANUAL = "manual"
    NUSMODS = "nusmods"


class NusmodsImport(models.Model):
    """One NUSMods timetable import (Track D). Its classes and exams point back here as a batch,
    so they can be re-imported or removed together without touching manual tasks.
    """

    class Status(models.TextChoices):
        PREVIEWED = "previewed"
        IMPORTED = "imported"
        REIMPORTED = "reimported"
        FAILED = "failed"

    device_id = models.CharField(max_length=64, db_index=True, default="")
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.CASCADE, related_name="nusmods_imports"
    )
    link = models.TextField()
    semester = models.CharField(max_length=20)  # e.g. 2026-s1, from the academic calendar
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.IMPORTED)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"NUSMods {self.semester} ({self.status})"


class Series(models.Model):
    """A weekly repeating class (Track B). Each session is a normal Activity row linked to it.

    Guest scope works like tasks: owner is null and device_id is the phone that made it.
    """

    class Recurrence(models.TextChoices):
        WEEKLY = "WEEKLY"

    device_id = models.CharField(max_length=64, db_index=True, default="")
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.CASCADE, related_name="series"
    )
    name = models.CharField(max_length=120)
    start_time = models.TimeField()
    end_time = models.TimeField()
    recurrence = models.CharField(max_length=10, choices=Recurrence.choices, default=Recurrence.WEEKLY)
    first_date = models.DateField()
    last_date = models.DateField()
    # Copied onto every session when it is made.
    demand = models.CharField(max_length=6, default="MEDIUM")
    importance = models.PositiveSmallIntegerField(null=True, blank=True, validators=ONE_TO_FIVE)
    urgency = models.PositiveSmallIntegerField(null=True, blank=True, validators=ONE_TO_FIVE)
    commitment = models.PositiveSmallIntegerField(null=True, blank=True, validators=ONE_TO_FIVE)
    source = models.CharField(max_length=10, choices=Source.choices, default=Source.MANUAL)
    import_batch = models.ForeignKey(
        NusmodsImport, null=True, blank=True, on_delete=models.SET_NULL, related_name="series"
    )
    # Which NUSMods class this is: "CS2113|Tutorial|5|Monday|14:00". Re-import matches on it.
    nusmods_key = models.CharField(max_length=120, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name_plural = "series"
        ordering = ["first_date", "start_time"]

    def __str__(self):
        return f"{self.name} (weekly from {self.first_date})"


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
    # Track C: remind the student this many minutes before the start (null = off). The phone
    # schedules the notification itself; the schedule is never stored here.
    reminder_minutes = models.PositiveSmallIntegerField(null=True, blank=True)
    # Track B: a session of a weekly series. Sessions are normal tasks, so list/plan keep working.
    series = models.ForeignKey(Series, null=True, blank=True, on_delete=models.CASCADE, related_name="sessions")
    occurrence_index = models.PositiveSmallIntegerField(null=True, blank=True)  # 0 = the first session
    cancelled = models.BooleanField(default=False)  # one session skipped: hidden, kept for the series
    # This session was edited on its own ("Only this session"), so series-wide edits leave it alone.
    series_override = models.BooleanField(default=False)
    source = models.CharField(max_length=10, choices=Source.choices, default=Source.MANUAL)
    # Track D: the NUSMods import this task came from, and its key (an exam: "CS2113|Exam").
    import_batch = models.ForeignKey(
        NusmodsImport, null=True, blank=True, on_delete=models.SET_NULL, related_name="activities"
    )
    nusmods_key = models.CharField(max_length=120, blank=True, default="")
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
