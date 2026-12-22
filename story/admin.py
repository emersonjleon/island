from django.contrib import admin

from .models import StoryProgress


@admin.register(StoryProgress)
class StoryProgressAdmin(admin.ModelAdmin):
    list_display = ("user", "mission", "stars", "best_ms", "completed_at")
    list_filter = ("mission", "stars")
    raw_id_fields = ("user",)
