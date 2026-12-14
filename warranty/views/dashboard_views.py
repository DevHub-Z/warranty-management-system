from django.shortcuts import render
from django.contrib.auth.decorators import login_required
from django.utils import timezone
from datetime import timedelta
from warranty.models import Warranty, Supplier


@login_required
def dashboard(request):
    """Dashboard with real statistics and recent warranties."""

    today = timezone.now().date()
    thirty_days_later = today + timedelta(days=30)

    qs = Warranty.objects.all()

    total = qs.count()
    active = qs.filter(status='active').count()
    expired = qs.filter(status='expired').count()

    # Expiring soon: active, expiry within next 30 days (today <= expiry <= today+30)
    expiring = qs.filter(
        status='active',
        expiry_date__gte=today,
        expiry_date__lte=thirty_days_later,
    ).count()

    # Recent warranties (5)
    recent = qs.select_related('supplier').order_by('-created_at')[:5]

    # Expiring warranties list (top 5)
    expiring_list = qs.filter(
        status='active',
        expiry_date__gte=today,
        expiry_date__lte=thirty_days_later,
    ).select_related('supplier').order_by('expiry_date')[:5]

    # Supplier count
    supplier_count = Supplier.objects.filter(is_active=True).count()

    context = {
        'total_warranties': total,
        'active_warranties': active,
        'expiring_warranties': expiring,
        'expired_warranties': expired,
        'supplier_count': supplier_count,
        'recent_warranties': recent,
        'expiring_list': expiring_list,
        'today': today,
    }
    return render(request, 'warranty/dashboard.html', context)


@login_required
def warranty_add(request):
    return render(request, 'warranty/warranty_add.html')