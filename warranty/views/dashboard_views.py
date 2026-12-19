from django.shortcuts import render
from django.contrib.auth.decorators import login_required
from django.utils import timezone
from datetime import timedelta
from django.db.models import Count, Q, Sum
from warranty.models import Warranty, Supplier, Dispatch, DispatchItem, Courier
from due.models import Customer as DueCustomer, Due as DueRecord, DuePayment


@login_required
def dashboard(request):
    """Dynamic dashboard with all statistics — Warranty + Due."""

    today = timezone.now().date()
    thirty_days_later = today + timedelta(days=30)

    # ═══════════════════════════════════════════════════════
    # WARRANTY STATS
    # ═══════════════════════════════════════════════════════
    qs = Warranty.objects.all()
    total_warranties = qs.count()
    pending_warranties = qs.filter(status='pending').count()
    approved_warranties = qs.filter(status='approved').count()
    active_warranties = qs.filter(status='active').count()
    expired_warranties = qs.filter(status='expired').count()
    claimed_warranties = qs.filter(delivered_to_customer=True).count()

    # Expiring soon (active, within 30 days)
    expiring_warranties = qs.filter(
        status='active',
        expiry_date__gte=today,
        expiry_date__lte=thirty_days_later,
    ).count()

    # Ready for delivery: supplier_to_shop or customer_delivered (not yet delivered)
    ready_for_delivery = Warranty.objects.filter(
        delivered_to_customer=False,
        dispatch_items__status__in=['supplier_to_shop', 'customer_delivered'],
    ).distinct().count()

    # ---- Dispatch Stats ----
    in_courier = DispatchItem.objects.filter(status='courier').count()
    supplier_received = DispatchItem.objects.filter(status='supplier_received').count()
    supplier_to_shop = DispatchItem.objects.filter(status='supplier_to_shop').count()
    customer_delivered_items = DispatchItem.objects.filter(status='customer_delivered').count()

    # ---- Delivery Charge Stats ----
    total_charge = qs.aggregate(total=Sum('delivery_charge'))['total'] or 0
    delivered_count = qs.filter(delivered_to_customer=True).count()

    # This month's charge
    month_start = today.replace(day=1)
    monthly_charge = qs.filter(
        delivered_to_customer=True,
        delivery_date__gte=month_start,
    ).aggregate(total=Sum('delivery_charge'))['total'] or 0

    # ---- Supplier + Courier ----
    supplier_count = Supplier.objects.filter(is_active=True).count()
    courier_count = Courier.objects.filter(is_active=True).count()

    # ---- Recent Warranties (5) ----
    recent_warranties = qs.select_related('supplier').order_by('-created_at')[:5]

    # ---- Expiring Soon List (5) ----
    expiring_list = qs.filter(
        status='active',
        expiry_date__gte=today,
        expiry_date__lte=thirty_days_later,
    ).select_related('supplier').order_by('expiry_date')[:5]

    # ---- Recent Dispatches (5) ----
    recent_dispatches = Dispatch.objects.select_related('supplier').prefetch_related(
        'items__warranty'
    ).order_by('-created_at')[:5]

    # ---- Warranty Status Breakdown (for chart) ----
    status_breakdown = [
        {'label': 'Pending', 'count': pending_warranties, 'color': '#f59e0b', 'bg': 'bg-amber-500'},
        {'label': 'Approved', 'count': approved_warranties, 'color': '#4f46e5', 'bg': 'bg-indigo-500'},
        {'label': 'Active', 'count': active_warranties, 'color': '#10b981', 'bg': 'bg-emerald-500'},
        {'label': 'Expired', 'count': expired_warranties, 'color': '#ef4444', 'bg': 'bg-rose-500'},
        {'label': 'Claimed', 'count': claimed_warranties, 'color': '#64748b', 'bg': 'bg-slate-500'},
    ]

    # ---- Dispatch Status Breakdown ----
    dispatch_breakdown = [
        {'label': 'In Courier', 'count': in_courier, 'bg': 'bg-blue-500'},
        {'label': 'Supplier Rec.', 'count': supplier_received, 'bg': 'bg-amber-500'},
        {'label': 'To Shop', 'count': supplier_to_shop, 'bg': 'bg-teal-500'},
        {'label': 'Delivered', 'count': customer_delivered_items, 'bg': 'bg-emerald-500'},
    ]

    # ---- Last 7 days trend (warranty created) ----
    last_7_days = []
    for i in range(6, -1, -1):
        day = today - timedelta(days=i)
        count = Warranty.objects.filter(created_at__date=day).count()
        last_7_days.append({
            'date': day.strftime('%d %b'),
            'short': day.strftime('%a'),
            'count': count,
        })

    max_trend = max([d['count'] for d in last_7_days] + [1])

    # ═══════════════════════════════════════════════════════
    # DUE STATS
    # ═══════════════════════════════════════════════════════
    due_customers_qs = DueCustomer.objects.all()
    due_total_customers = due_customers_qs.count()

    # Customers with balance vs clear
    due_customers_with_balance = 0
    due_customers_clear = 0
    for c in due_customers_qs:
        if c.total_due > 0:
            due_customers_with_balance += 1
        else:
            due_customers_clear += 1

    # Totals
    due_total_amount = DueRecord.objects.aggregate(t=Sum('amount'))['t'] or 0
    due_total_paid = DuePayment.objects.aggregate(t=Sum('amount'))['t'] or 0
    due_outstanding = due_total_amount - due_total_paid

    # Collection ratio (percentages)
    if due_total_amount > 0:
        due_collection_rate = float((due_total_paid / due_total_amount) * 100)
        due_outstanding_rate = float((due_outstanding / due_total_amount) * 100)
    else:
        due_collection_rate = 0.0
        due_outstanding_rate = 0.0

    due_count = DueRecord.objects.count()
    due_payment_count = DuePayment.objects.count()

    # Overdue count
    due_overdue_count = 0
    for d in DueRecord.objects.prefetch_related('payments'):
        if d.status != 'paid' and d.due_date and d.due_date < today:
            due_overdue_count += 1

    # Recent dues (5 latest) with computed values attached
    recent_dues = list(
        DueRecord.objects.select_related('customer').order_by('-created_at')[:5]
    )
    for d in recent_dues:
        d.computed_paid = d.paid_amount
        d.computed_remaining = d.remaining
        d.computed_status = d.status

    # Recent payments (5 latest)
    recent_payments = DuePayment.objects.select_related('customer').order_by('-paid_at')[:5]

    # ═══════════════════════════════════════════════════════
    # CONTEXT
    # ═══════════════════════════════════════════════════════
    context = {
        # ── Warranty stats ──
        'total_warranties': total_warranties,
        'pending_warranties': pending_warranties,
        'approved_warranties': approved_warranties,
        'active_warranties': active_warranties,
        'expired_warranties': expired_warranties,
        'claimed_warranties': claimed_warranties,
        'expiring_warranties': expiring_warranties,
        'ready_for_delivery': ready_for_delivery,

        # ── Dispatch stats ──
        'in_courier': in_courier,
        'supplier_received': supplier_received,
        'supplier_to_shop': supplier_to_shop,
        'customer_delivered_items': customer_delivered_items,

        # ── Delivery Charge ──
        'total_charge': total_charge,
        'delivered_count': delivered_count,
        'monthly_charge': monthly_charge,

        # ── Counts ──
        'supplier_count': supplier_count,
        'courier_count': courier_count,

        # ── Lists ──
        'recent_warranties': recent_warranties,
        'expiring_list': expiring_list,
        'recent_dispatches': recent_dispatches,

        # ── Breakdown ──
        'status_breakdown': status_breakdown,
        'dispatch_breakdown': dispatch_breakdown,
        'last_7_days': last_7_days,
        'max_trend': max_trend,

        'today': today,

        # ═══════════════════════════════════════════════════════
        # DUE stats
        # ═══════════════════════════════════════════════════════
        'due_total_customers': due_total_customers,
        'due_customers_with_balance': due_customers_with_balance,
        'due_customers_clear': due_customers_clear,
        'due_total_amount': due_total_amount,
        'due_total_paid': due_total_paid,
        'due_outstanding': due_outstanding,
        'due_collection_rate': due_collection_rate,
        'due_outstanding_rate': due_outstanding_rate,
        'due_count': due_count,
        'due_payment_count': due_payment_count,
        'due_overdue_count': due_overdue_count,
        'recent_dues': recent_dues,
        'recent_payments': recent_payments,
    }
    return render(request, 'warranty/dashboard.html', context)