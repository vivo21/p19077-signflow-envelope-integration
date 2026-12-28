"""X-User-Id 请求头身份识别（v1 起沿用）。"""
from .models import User


def current_user(request):
    raw = request.headers.get("X-User-Id")
    if raw is None:
        return None
    try:
        user_id = int(raw)
    except (TypeError, ValueError):
        return None
    return User.objects.filter(pk=user_id).first()
