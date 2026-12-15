"""Adds the 9 Talk phrase cards (from the Figma frame "Talk · All phrases").

A migration runs once per database, so redeploying never duplicates or resets them.
"""
from django.db import migrations

PHRASES = [
    ("help", "Help", "🙋", "I need help", "I need assistance."),
    ("entrance", "Help", "♿", "Accessible entrance?", "Where is the accessible entrance?"),
    ("hello", "Talking", "👋", "Hello!", "Hello!"),
    ("wait", "Talking", "⏳", "Please wait, I’m typing", "Please wait, I’m typing."),
    ("cant-talk", "Talking", "🤐", "I understand, but can’t talk", "I can’t talk right now, but I understand."),
    ("type", "Talking", "⌨️", "Please type your reply", "Please type your reply."),
    ("repeat", "Talking", "🔁", "Please repeat", "Could you repeat that?"),
    ("quiet", "Breaks", "🔇", "Quiet room", "I need a quiet space."),
    ("break", "Breaks", "☕", "I need a break", "I need a break."),
]


def add_phrases(apps, schema_editor):
    Phrase = apps.get_model("core", "Phrase")
    for order, (id, group, icon, label, text) in enumerate(PHRASES):
        Phrase.objects.get_or_create(id=id, defaults=dict(group=group, icon=icon, label=label, text=text, order=order))


def remove_phrases(apps, schema_editor):
    apps.get_model("core", "Phrase").objects.filter(id__in=[p[0] for p in PHRASES]).delete()


class Migration(migrations.Migration):
    dependencies = [("core", "0001_initial")]
    operations = [migrations.RunPython(add_phrases, remove_phrases)]
