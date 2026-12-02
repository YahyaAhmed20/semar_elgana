from .models import AuditLog


def get_audit_logs(*, limit=100):
    return (
        AuditLog.objects
        .select_related("actor")
        .order_by("-created_at", "-id")[:limit]
    )