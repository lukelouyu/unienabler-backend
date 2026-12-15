from django.contrib import admin

from .models import Activity, Phrase


@admin.register(Activity)
class ActivityAdmin(admin.ModelAdmin):
    list_display = ("name", "date", "start_time", "end_time", "demand", "completed")
    list_filter = ("completed", "demand", "date")
    search_fields = ("name",)


@admin.register(Phrase)
class PhraseAdmin(admin.ModelAdmin):
    list_display = ("label", "group", "icon", "order")
    list_editable = ("order",)
