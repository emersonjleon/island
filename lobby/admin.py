from django.contrib import admin

from .models import Game, GamePlayer, GuestInvite, PremiumGuest, SavedSettings


class GamePlayerInline(admin.TabularInline):
    model = GamePlayer
    extra = 0


@admin.register(Game)
class GameAdmin(admin.ModelAdmin):
    list_display = ("code", "host", "status", "preset", "created_at", "started_at")
    list_filter = ("status", "preset")
    search_fields = ("code", "host__username")
    readonly_fields = ("code",)
    inlines = [GamePlayerInline]


@admin.register(SavedSettings)
class SavedSettingsAdmin(admin.ModelAdmin):
    list_display = ("name", "owner", "preset", "updated_at")
    search_fields = ("name", "owner__username")


@admin.register(PremiumGuest)
class PremiumGuestAdmin(admin.ModelAdmin):
    list_display = ("host", "guest", "created_at")
    search_fields = ("host__username", "guest__username")


@admin.register(GuestInvite)
class GuestInviteAdmin(admin.ModelAdmin):
    list_display = ("game", "host", "guest", "created_at", "used_at")
    search_fields = ("game__code", "host__username", "guest__username")
