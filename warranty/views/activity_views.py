from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import render
from django.utils import timezone
from warranty.models import ActivityLog


# ============================================================
# LOG ACTIVITY — Helper
# ============================================================
def log_activity(user, action, description='', obj_type='', obj_id=None):
    """Helper to create an activity log entry."""
    try:
        ActivityLog.objects.create(
            user=user if user.is_authenticated else None,
            action=action,
            description=description,
            related_object_type=obj_type,
            related_object_id=obj_id,
        )
    except Exception as e:
        print(f"[Activity Log Error] {e}")


# ============================================================
# ACTIVITY HISTORY — JSON (for notification bell)
# ============================================================
@login_required
def activity_history(request):
    """Return recent activity logs (JSON) for notification bell."""
    limit = int(request.GET.get('limit', 20))
    logs = ActivityLog.objects.select_related('user').order_by('-created_at')[:limit]

    data = []
    for log in logs:
        data.append({
            'id': log.pk,
            'action': log.action,
            'action_display': log.get_action_display(),
            'description': log.description,
            'user': log.user.username if log.user else 'System',
            'created_at': log.created_at.strftime('%d %b %Y, %H:%M'),
            'created_ago': time_ago(log.created_at),
            'object_type': log.related_object_type,
            'object_id': log.related_object_id,
        })

    return JsonResponse({
        'success': True,
        'logs': data,
        'count': ActivityLog.objects.count(),
    })


# ============================================================
# ACTIVITY LOG — Full Page (date-wise filter)
# ============================================================
# ============================================================
# ACTIVITY LOG — Full Page (date-wise filter) — ADMIN ONLY
# ============================================================
@login_required
def activity_log(request):
    """Full activity log page — all history, date-wise. Admin only."""
    from django.core.paginator import Paginator
    from django.db.models import Q
    from datetime import datetime, timedelta
    from django.contrib import messages
    from django.shortcuts import redirect

    # Permission check — admin only
    if not request.user.is_superuser:
        messages.error(request, "You don't have permission to access activity log.")
        return redirect('warranty:dashboard')

    query = request.GET.get('q', '').strip()
    user_filter = request.GET.get('user', '').strip()
    action_filter = request.GET.get('action', '').strip()
    date_from = request.GET.get('date_from', '').strip()
    date_to = request.GET.get('date_to', '').strip()
    date_range = request.GET.get('range', '').strip()

    logs = ActivityLog.objects.select_related('user').order_by('-created_at')

    # Search query
    if query:
        logs = logs.filter(
            Q(description__icontains=query) |
            Q(action__icontains=query) |
            Q(user__username__icontains=query)
        )

    # User filter
    if user_filter:
        logs = logs.filter(user_id=user_filter)

    # Action filter
    if action_filter:
        logs = logs.filter(action=action_filter)

    # Date range quick filter
    if date_range == 'today':
        logs = logs.filter(created_at__date=timezone.now().date())
    elif date_range == 'yesterday':
        yesterday = timezone.now().date() - timedelta(days=1)
        logs = logs.filter(created_at__date=yesterday)
    elif date_range == 'week':
        week_ago = timezone.now().date() - timedelta(days=7)
        logs = logs.filter(created_at__date__gte=week_ago)
    elif date_range == 'month':
        month_ago = timezone.now().date() - timedelta(days=30)
        logs = logs.filter(created_at__date__gte=month_ago)

    # Custom date range
    if date_from:
        try:
            logs = logs.filter(created_at__date__gte=datetime.strptime(date_from, '%Y-%m-%d').date())
        except (ValueError, TypeError):
            pass
    if date_to:
        try:
            logs = logs.filter(created_at__date__lte=datetime.strptime(date_to, '%Y-%m-%d').date())
        except (ValueError, TypeError):
            pass

    # Pagination
    paginator = Paginator(logs, 25)
    page_obj = paginator.get_page(request.GET.get('page'))

    # Users (for filter dropdown)
    from django.contrib.auth import get_user_model
    User = get_user_model()
    all_users = User.objects.all().order_by('username')

    # Counts
    total_logs = logs.count()

    context = {
        'page_obj': page_obj,
        'query': query,
        'user_filter': user_filter,
        'action_filter': action_filter,
        'date_from': date_from,
        'date_to': date_to,
        'date_range': date_range,
        'all_users': all_users,
        'total_logs': total_logs,
        'action_choices': ActivityLog.ACTION_CHOICES,
    }
    return render(request, 'warranty/activity_log.html', context)


# ============================================================
# TIME AGO
# ============================================================
def time_ago(dt):
    """Return human-friendly 'x minutes ago' string."""
    now = timezone.now()
    diff = now - dt
    seconds = int(diff.total_seconds())

    if seconds < 60:
        return f"{seconds}s ago"
    elif seconds < 3600:
        return f"{seconds // 60}m ago"
    elif seconds < 86400:
        return f"{seconds // 3600}h ago"
    elif seconds < 604800:
        return f"{seconds // 86400}d ago"
    else:
        return dt.strftime('%d %b')