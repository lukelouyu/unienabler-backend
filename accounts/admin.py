from django.contrib import admin

from .models import RefreshToken, User


@admin.register(User)
class UserAdmin(admin.ModelAdmin):
    list_display = ("email", "is_staff", "date_joined")
    search_fields = ("email",)
    exclude = ("password",)


@admin.register(RefreshToken)
class RefreshTokenAdmin(admin.ModelAdmin):
    list_display = ("user", "device_id", "created_at", "expires_at", "revoked_at")
    readonly_fields = ("token_hash",)
