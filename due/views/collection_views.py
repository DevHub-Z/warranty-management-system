# due/views/collection_views.py

import csv
import json
import logging
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation

from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import (
    DecimalField, F, OuterRef, Q, Subquery, Sum, Value,
)
from django.db.models.functions import Coalesce
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from due.models import Customer, Due, DuePayment

logger = logging.getLogger(__name__)

MAX_EXPORT_ROWS = 5000
PAGE_SIZE = 25

_ZERO = Value(Decimal('0'), output_field=DecimalField(max_digits=14, decimal_places=2))

_VALID_PAYMENT_METHODS = {
    m[0] if isinstance(m, (tuple, list)) else m
    for m in DuePayment.PAYMENT_METHODS
}


# ============================================================
# HELPERS
# ============================================================
def _parse_decimal(val, default='0'):
    try:
        d = Decimal(str(val))
        return d if d.is_finite() else Decimal(default)
    except (InvalidOperation, TypeError, ValueError):
        return Decimal(default)


def _parse_date(val):
    if not val:
        return None
    try:
        return datetime.strptime(val, '%Y-%m-%d').date()
    except (ValueError, TypeError):
        return None


def _clean_payment_method(val):
    method = (val or 'cash').strip()
    return method if method in _VALID_PAYMENT_METHODS else 'cash'


def _paid_per_due_subquery():
    """Total paid per Due (real columns)."""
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


def _build_payment_queryset(request):
    query = (request.GET.get('q') or '').strip()
    period = (request.GET.get('period') or 'all').strip()

    qs = DuePayment.objects.select_related('customer', 'due').all()

    if query:
        qs = qs.filter(
            Q(customer__name__icontains=query)
            | Q(customer__customer_id__icontains=query)
            | Q(customer__phone__icontains=query)
            | Q(note__icontains=query)
        )

    now = timezone.now()
    if period == 'week':
        qs = qs.filter(paid_at__gte=now - timedelta(days=7))
    elif period == 'month':
        qs = qs.filter(paid_at__gte=now - timedelta(days=30))
    elif period == 'year':
        qs = qs.filter(paid_at__gte=now - timedelta(days=365))

    return qs, query, period


def _allocate_payment(customer, amount):
    """FIFO-allocate `amount` across the customer's open dues.

    `Due.remaining` is a Python property — NOT a DB column — so we CANNOT
    `.filter(remaining__gt=0)`. Instead we fetch all dues for the
    customer and read `.remaining` per row (one query per due — fine for
    the typical 1-5 open dues per customer).

    Returns a list of (due, amount_to_apply). Raises ValueError if the
    dues cannot absorb the full amount (data inconsistency).
    """
    remaining_to_apply = amount
    allocations = []

    # Fetch all dues for this customer ordered oldest-first, with their
    # payments prefetched so `.remaining` doesn't issue N+1 queries.
    dues = (
        customer.dues
        .prefetch_related('payments')
        .order_by('due_date', 'id')
    )

    for d in dues:
        if remaining_to_apply <= 0:
            break
        # `d.remaining` uses `d.payments` — now prefetched, so no extra query.
        d_remaining = d.remaining
        if d_remaining <= 0:
            continue
        apply = min(remaining_to_apply, d_remaining)
        allocations.append((d, apply))
        remaining_to_apply -= apply

    if remaining_to_apply > 0:
        raise ValueError(
            f'Dues cannot absorb full amount; {remaining_to_apply} unallocated'
        )

    return allocations


# ============================================================
# COLLECTION LIST
# ============================================================
@login_required
def collection_list(request):
    payments, query, period = _build_payment_queryset(request)

    today = timezone.localdate()
    month_start = today.replace(day=1)

    total_payments = payments.count()
    total_collection = payments.aggregate(t=Sum('amount'))['t'] or Decimal('0')
    today_collection = (
        payments.filter(paid_at__date=today).aggregate(t=Sum('amount'))['t']
        or Decimal('0')
    )
    month_collection = (
        payments.filter(paid_at__date__gte=month_start).aggregate(t=Sum('amount'))['t']
        or Decimal('0')
    )

    paginator = Paginator(payments.order_by('-paid_at', '-id'), PAGE_SIZE)
    page_obj = paginator.get_page(request.GET.get('page'))

    context = {
        'page_obj': page_obj,
        'query': query,
        'period': period,
        'total_payments': total_payments,
        'total_collection': total_collection,
        'today_collection': today_collection,
        'month_collection': month_collection,
        'today': today.isoformat(),
    }
    return render(request, 'due/collection_list.html', context)


# ============================================================
# COLLECTION SAVE
# ============================================================
@login_required
@require_POST
def collection_save(request):
    # ── Parse JSON ──────────────────────────────────────────
    try:
        data = json.loads(request.body.decode('utf-8'))
    except Exception:
        logger.warning('collection_save: invalid JSON body')
        return JsonResponse(
            {'success': False, 'message': 'Invalid JSON data'}, status=400
        )

    # ── Validate customer id ────────────────────────────────
    customer_id = data.get('customer_id')
    if not customer_id:
        return JsonResponse(
            {'success': False, 'message': 'Please select a customer'}, status=400
        )

    # ── Validate amount ─────────────────────────────────────
    amount = _parse_decimal(data.get('amount'), '0')
    if amount <= 0:
        return JsonResponse(
            {'success': False, 'message': 'Collection amount must be greater than 0'},
            status=400,
        )

    # ── Date ────────────────────────────────────────────────
    date_val = _parse_date(data.get('date'))
    if date_val:
        paid_at = timezone.make_aware(
            datetime.combine(date_val, datetime.min.time()),
            timezone.get_current_timezone(),
        )
    else:
        paid_at = timezone.now()

    note = (data.get('note') or '').strip()
    payment_method = _clean_payment_method(data.get('payment_method'))

    # ── Save inside one atomic, locked block ────────────────
    try:
        with transaction.atomic():
            try:
                customer = (
                    Customer.objects.select_for_update().get(pk=customer_id)
                )
            except (Customer.DoesNotExist, ValueError, TypeError):
                return JsonResponse(
                    {'success': False, 'message': 'Customer not found'}, status=404
                )

            total_due = customer.total_due
            if amount > total_due:
                return JsonResponse(
                    {
                        'success': False,
                        'message': (
                            f'Collection amount cannot exceed total due '
                            f'(৳{total_due:.2f})'
                        ),
                    },
                    status=400,
                )

            # FIFO allocation across open dues
            try:
                allocations = _allocate_payment(customer, amount)
            except ValueError as e:
                logger.error(
                    'collection_save: allocation mismatch customer=%s amount=%s err=%s',
                    customer_id, amount, e,
                )
                return JsonResponse(
                    {
                        'success': False,
                        'message': 'Due data is inconsistent; please contact admin.',
                    },
                    status=400,
                )

            created = []
            for due, apply in allocations:
                created.append(
                    DuePayment.objects.create(
                        customer=customer,
                        due=due,
                        amount=apply,
                        payment_method=payment_method,
                        note=note or None,
                        paid_at=paid_at,
                    )
                )

    except Exception:
        logger.exception('collection_save: save failed customer=%s', customer_id)
        return JsonResponse(
            {'success': False, 'message': 'Save failed. Please try again.'},
            status=400,
        )

    # ── Build response ──────────────────────────────────────
    primary = created[0]
    response = {
        'success': True,
        'message': f'Collection saved. Amount: ৳{amount}',
        'payment': {
            'id': primary.id,
            'amount': float(primary.amount),
            'customer_id': customer.customer_id,
            'customer_name': customer.name,
        },
    }
    if len(created) > 1:
        response['split'] = [
            {
                'payment_id': p.id,
                'due_id': p.due_id,
                'amount': float(p.amount),
            }
            for p in created
        ]
        response['message'] = (
            f'Collection saved across {len(created)} dues. Amount: ৳{amount}'
        )
    return JsonResponse(response)


# ============================================================
# PAYMENT DELETE
# ============================================================
@login_required
@require_POST
def payment_delete(request, pk):
    payment = get_object_or_404(DuePayment, pk=pk)
    payment_id = payment.id

    try:
        with transaction.atomic():
            payment.delete()
    except Exception:
        logger.exception('payment_delete: failed pk=%s', pk)
        return JsonResponse(
            {'success': False, 'message': 'Delete failed. Please try again.'},
            status=400,
        )

    return JsonResponse(
        {'success': True, 'message': f'Payment #{payment_id} deleted successfully.'}
    )


# ============================================================
# COLLECTION EXPORT
# ============================================================
@login_required
def collection_export(request):
    fmt = (request.GET.get('format') or 'excel').lower()
    if fmt not in ('excel', 'csv'):
        fmt = 'excel'

    payments, _query, _period = _build_payment_queryset(request)
    payments = payments.order_by('-paid_at', '-id')

    row_count = payments.count()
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
        'Payment ID', 'Customer', 'Customer ID', 'Phone',
        'Amount', 'Method', 'Note', 'Paid At',
    ]
    rows = []
    for p in payments:
        rows.append([
            p.id,
            p.customer.name,
            p.customer.customer_id,
            p.customer.phone,
            float(p.amount),
            p.get_payment_method_display(),
            p.note or '',
            p.paid_at.strftime('%Y-%m-%d %H:%M') if p.paid_at else '',
        ])

    stamp = timezone.localdate().isoformat()

    if fmt == 'csv':
        response = HttpResponse(content_type='text/csv; charset=utf-8')
        response['Content-Disposition'] = (
            f'attachment; filename="collections_{stamp}.csv"'
        )
        writer = csv.writer(response)
        writer.writerow(headers)
        writer.writerows(rows)
        return response

    try:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    except ImportError:
        logger.exception('collection_export: openpyxl not installed')
        return JsonResponse(
            {
                'success': False,
                'message': 'Excel export unavailable (openpyxl missing). Use CSV.',
            },
            status=500,
        )

    wb = Workbook()
    ws = wb.active
    ws.title = 'Collections'

    header_font = Font(bold=True, color='FFFFFF', size=11)
    header_fill = PatternFill(
        start_color='10B981', end_color='10B981', fill_type='solid'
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
        f'attachment; filename="collections_{stamp}.xlsx"'
    )
    wb.save(response)
    return response