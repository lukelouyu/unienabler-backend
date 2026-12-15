from django.http import JsonResponse


def not_found(request, *args, **kwargs):
    return JsonResponse({"error": "Endpoint not found", "path": request.path}, status=404)


def json_not_found(request, exception=None):
    return not_found(request)


def json_server_error(request):
    return JsonResponse({"error": "Unexpected server error"}, status=500)
