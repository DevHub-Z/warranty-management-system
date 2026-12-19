# due/views/due_list_views.py

import csv
import logging
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import (
    DecimalField, ExpressionWrapper, OuterRef, Q, Subquery, Sum, Value,
)
from django.db.models.functions import Coalesce
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from due.models import Due, DuePayment

logger = logging.getLogger(__name__)

MAX_EXPORT_ROWS = 5000
PAGE_SIZE = 25

_ZERO = Value(Decimal('0'), output_field=DecimalField(max_digits=14, decimal_places=2))


# ============================================================
# HELPERS
# ============================================================
def _paid_per_due_subquery():
    return Coalesce(
        Subquery(
            DuePayment.objects
            .filter(due=OuterRef('pk'))
            .values('due')
            .annotate(total=Sum('amount'))
            .values('total')[:1],
            output_field=DecimalField(max_digits=14, decimal_places=2),
        ),
        _ZERO,
    )


def _remaining_per_due_subquery():
    return ExpressionWrapper(
        Coalesce(
            Subquery(
                Due.objects
                .filter(pk=OuterRef('pk'))
                .values('amount')[:1],
                output_field=DecimalField(max_digits=14, decimal_places=2),
            ),
            _ZERO,
        )
        - _paid_per_due_subquery(),
        output_field=DecimalField(max_digits=14, decimal_places=2),
    )


def _apply_due_filters(request):
    query = (request.GET.get('q') or '').strip()
    status = (request.GET.get('status') or 'all').strip()
    period = (request.GET.get('period') or 'all').strip()

    qs = (
        Due.objects
        .select_related('customer')
        .annotate(_paid=_paid_per_due_subquery())
    )

    if query:
        qs = qs.filter(
            Q(customer__name__icontains=query)
            | Q(customer__customer_id__icontains=query)
            | Q(customer__phone__icontains=query)
            | Q(invoice_ref__icontains=query)
            | Q(description__icontains=query)
            | Q(remarks__icontains=query)
        )

    now = timezone.now()
    if period == 'week':
        qs = qs.filter(created_at__gte=now - timedelta(days=7))
    elif period == 'month':
        qs = qs.filter(created_at__gte=now - timedelta(days=30))
    elif period == 'year':
        qs = qs.filter(created_at__gte=now - timedelta(days=365))

    if status == 'unpaid':
        qs = qs.filter(_paid=0)
    elif status == 'partial':
        qs = qs.annotate(_remaining=_remaining_per_due_subquery()).filter(
            _paid__gt=0, _remaining__gt=0
        )
    elif status == 'paid':
        qs = qs.annotate(_remaining=_remaining_per_due_subquery()).filter(
            _remaining__lte=0
        )

    return qs, query, status, period


# ============================================================
# DUE LIST
# ============================================================
@login_required
def due_list(request):
    dues, query, status, period = _apply_due_filters(request)

    all_dues = Due.objects.annotate(_paid=_paid_per_due_subquery())

    total_dues = all_dues.count()
    total_amount = all_dues.aggregate(t=Sum('amount'))['t'] or Decimal('0')
    total_paid = all_dues.aggregate(t=Sum('_paid'))['t'] or Decimal('0')
    total_remaining = total_amount - total_paid

    paid_count = (
        all_dues.annotate(_remaining=_remaining_per_due_subquery())
        .filter(_remaining__lte=0)
        .count()
    )
    unpaid_count = all_dues.filter(_paid=0).count()
    partial_count = (
        all_dues.annotate(_remaining=_remaining_per_due_subquery())
        .filter(_paid__gt=0, _remaining__gt=0)
        .count()
    )

    paginator = Paginator(dues.order_by('-created_at', '-id'), PAGE_SIZE)
    page_obj = paginator.get_page(request.GET.get('page'))

    for d in page_obj:
        d.computed_paid = d._paid
        d.computed_remaining = d.amount - d._paid
        if d._paid >= d.amount:
            d.computed_status = 'paid'
        elif d._paid > 0:
            d.computed_status = 'partial'
        else:
            d.computed_status = 'unpaid'

    context = {
        'page_obj': page_obj,
        'query': query,
        'status': status,
        'period': period,
        'total_dues': total_dues,
        'total_amount': total_amount,
        'total_paid': total_paid,
        'total_remaining': total_remaining,
        'unpaid_count': unpaid_count,
        'partial_count': partial_count,
        'paid_count': paid_count,
    }
    return render(request, 'due/due_list.html', context)


# ============================================================
# DUE DETAIL — JSON
# ============================================================
@login_required
def due_detail(request, pk):
    due = get_object_or_404(
        Due.objects.select_related('customer').annotate(_paid=_paid_per_due_subquery()),
        pk=pk,
    )

    items = [
        {
            'id': it.pk,
            'product_name': it.product_name,
            'qty': float(it.qty),
            'price': float(it.price),
            'total': float(it.total),
        }
        for it in due.items.all()
    ]

    payments = [
        {
            'id': p.pk,
            'amount': float(p.amount),
            'payment_method': p.get_payment_method_display(),
            'paid_at': p.paid_at.strftime('%d %b %Y, %I:%M %p') if p.paid_at else '',
            'note': p.note or '',
        }
        for p in due.payments.all()
    ]

    paid = due._paid
    remaining = due.amount - paid
    if paid >= due.amount:
        status = 'paid'
    elif paid > 0:
        status = 'partial'
    else:
        status = 'unpaid'

    return JsonResponse({
        'success': True,
        'due': {
            'id': due.pk,
            'customer_id': due.customer.customer_id,
            'customer_name': due.customer.name,
            'customer_phone': due.customer.phone,
            'amount': float(due.amount),
            'paid': float(paid),
            'remaining': float(remaining),
            'status': status,
            'invoice_ref': due.invoice_ref or '',
            'description': due.description or '',
            'remarks': due.remarks or '',
            'due_date': due.due_date.strftime('%d %b %Y') if due.due_date else '',
            'expected_date': due.expected_date.strftime('%d %b %Y') if due.expected_date else '',
            'created_at': due.created_at.strftime('%d %b %Y, %I:%M %p') if due.created_at else '',
            'items': items,
            'payments': payments,
        },
    })


# ============================================================
# DUE DELETE — AJAX
# ============================================================
@login_required
@require_POST
def due_delete(request, pk):
    try:
        with transaction.atomic():
            due = get_object_or_404(Due.objects.select_for_update(), pk=pk)
            if due.payments.exists():
                return JsonResponse(
                    {
                        'success': False,
                        'message': (
                            'Cannot delete — payments exist for this due. '
                            'Delete payments first.'
                        ),
                    },
                    status=400,
                )
            due_id = due.id
            due.delete()
    except Exception:
        logger.exception('due_delete failed pk=%s', pk)
        return JsonResponse(
            {'success': False, 'message': 'Delete failed. Please try again.'},
            status=400,
        )

    return JsonResponse(
        {'success': True, 'message': f'Due #{due_id} deleted successfully.'}
    )


# ============================================================
# DUE EXPORT — Excel + CSV
# ============================================================
@login_required
def due_export(request):
    fmt = (request.GET.get('format') or 'excel').lower()
    if fmt not in ('excel', 'csv'):
        fmt = 'excel'

    dues, _query, _status, _period = _apply_due_filters(request)
    dues = dues.order_by('-created_at', '-id')

    row_count = dues.count()
    if row_count > MAX_EXPORT_ROWS:
        return JsonResponse(
            {
                'success': False,
                'message': (
                    f'Too many rows to export ({row_count}). '
                    f'Maximum is {MAX_EXPORT_ROWS}; narrow the filter.'
                ),
            },
            status=400,
        )

    headers = [
        'Due ID', 'Customer', 'Customer ID', 'Phone',
        'Amount', 'Paid', 'Remaining', 'Status',
        'Due Date', 'Expected Date', 'Created At',
    ]
    rows = []
    for d in dues:
        paid = d._paid
        remaining = d.amount - paid
        if paid >= d.amount:
            status = 'paid'
        elif paid > 0:
            status = 'partial'
        else:
            status = 'unpaid'
        rows.append([
            d.id,
            d.customer.name,
            d.customer.customer_id,
            d.customer.phone,
            float(d.amount),
            float(paid),
            float(remaining),
            status,
            d.due_date.strftime('%Y-%m-%d') if d.due_date else '',
            d.expected_date.strftime('%Y-%m-%d') if d.expected_date else '',
            d.created_at.strftime('%Y-%m-%d %H:%M') if d.created_at else '',
        ])

    stamp = timezone.localdate().isoformat()

    if fmt == 'csv':
        response = HttpResponse(content_type='text/csv; charset=utf-8')
        response['Content-Disposition'] = (
            f'attachment; filename="dues_{stamp}.csv"'
        )
        writer = csv.writer(response)
        writer.writerow(headers)
        writer.writerows(rows)
        return response

    try:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    except ImportError:
        logger.exception('due_export: openpyxl not installed')
        return JsonResponse(
            {
                'success': False,
                'message': 'Excel export unavailable (openpyxl missing). Use CSV.',
            },
            status=500,
        )

    wb = Workbook()
    ws = wb.active
    ws.title = 'Dues'

    header_font = Font(bold=True, color='FFFFFF', size=11)
    header_fill = PatternFill(
        start_color='F97316', end_color='F97316', fill_type='solid'
    )
    center = Alignment(horizontal='center', vertical='center')
    thin_border = Border(
        left=Side(style='thin', color='D1D5DB'),
        right=Side(style='thin', color='D1D5DB'),
        top=Side(style='thin', color='D1D5DB'),
        bottom=Side(style='thin', color='D1D5DB'),
    )

    ws.append(headers)
    for cell in ws[1]:
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = center
        cell.border = thin_border

    for row in rows:
        ws.append(row)
        for cell in ws[ws.max_row]:
            cell.border = thin_border

    for col_idx, header in enumerate(headers, 1):
        max_length = len(str(header))
        for row in rows:
            val = row[col_idx - 1]
            max_length = max(max_length, len(str(val)) if val is not None else 0)
        col_letter = ws.cell(row=1, column=col_idx).column_letter
        ws.column_dimensions[col_letter].width = min(max_length + 3, 40)

    ws.freeze_panes = 'A2'

    response = HttpResponse(
        content_type=(
            'application/vnd.openxmlformats-officedocument.'
            'spreadsheetml.sheet'
        )
    )
    response['Content-Disposition'] = (
        f'attachment; filename="dues_{stamp}.xlsx"'
    )
    wb.save(response)
    return response