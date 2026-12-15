from django.conf import settings
from django.contrib import admin
from django.urls import path, re_path

from core.api import api
from core.views import json_not_found, json_server_error, not_found

urlpatterns = [
    path("api/", api.urls),
    re_path(r"^api(/.*)?$", not_found),  # any other /api path gives JSON, not an HTML page
]
if settings.ADMIN_ENABLED:
    urlpatterns.insert(0, path("admin/", admin.site.urls))

handler404 = json_not_found
handler500 = json_server_error
