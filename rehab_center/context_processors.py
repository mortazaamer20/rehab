def session_info(request):
    if not request.user.is_authenticated:
        return {}
    try:
        remaining = request.session.get_expiry_age()
    except Exception:
        remaining = 28800
    return {"session_remaining_seconds": remaining}
