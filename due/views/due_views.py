# due/views/due_views.py

import json
import logging
from decimal import Decimal, InvalidOperation
from datetime import datetime

from django.contrib.auth.decorators import login_required
from django.db import connection, transaction
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_POST

from due.models import Customer, Due, DueItem, DuePayment

logger = logging.getLogger(__name__)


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


@login_required
def due_entry(request):
    return render(request, 'due/due_entry.html', {
        'today': timezone.localdate().isoformat(),
    })


@login_required
def customer_search(request):
    q = (request.GET.get('q') or '').strip()

    qs = Customer.objects.all()
    if q:
        qs = qs.filter(
            Q(name__icontains=q) |
            Q(phone__icontains=q) |
            Q(customer_id__icontains=q)
        )
    qs = qs.order_by('name')[:20]

    customers = [{
        'id': c.id,
        'customer_id': c.customer_id,
        'name': c.name,
        'phone': c.phone,
        'address': c.address or '',
        'total_due': float(c.total_due),
    } for c in qs]

    return JsonResponse({'success': True, 'customers': customers})


@login_required
@require_POST
def due_save(request):
    try:
        data = json.loads(request.body.decode('utf-8'))
    except Exception as e:
        return JsonResponse({'success': False,
                             'message': f'Invalid JSON data: {e}'}, status=400)

    # ── Customer ──────────────────────────────
    customer_id = data.get('customer_id')
    if not customer_id:
        return JsonResponse({'success': False,
                             'message': 'Customer select koro'}, status=400)

    try:
        customer = Customer.objects.get(pk=customer_id)
    except (Customer.DoesNotExist, ValueError, TypeError):
        return JsonResponse({'success': False,
                             'message': 'Customer paoa jayni'}, status=404)

    # ── Items ─────────────────────────────────
    products = data.get('products') or []
    items_total = Decimal('0')
    clean_items = []

    for p in products:
        pname = (p.get('product_name') or '').strip()
        qty = _parse_decimal(p.get('qty'), '0')
        price = _parse_decimal(p.get('price'), '0')

        if not pname or qty <= 0:
            continue

        line_total = qty * price
        items_total += line_total
        clean_items.append({
            'product_name': pname,
            'qty': qty,
            'price': price,
            'total': line_total,
        })

    # ── Totals ────────────────────────────────
    direct_due = _parse_decimal(data.get('direct_due'), '0')
    total_due_amount = direct_due + items_total

    if total_due_amount <= 0:
        return JsonResponse({'success': False,
                             'message': 'Due amount must be greater than zero'},
                            status=400)

    date_val = _parse_date(data.get('date')) or timezone.localdate()
    expected_date = _parse_date(data.get('expected_date'))
    if expected_date and expected_date < date_val:
        return JsonResponse({'success': False,
                             'message': 'Expected date cannot be before due date'},
                            status=400)

    paid_amount = _parse_decimal(data.get('paid_amount'), '0')
    if paid_amount < 0:
        paid_amount = Decimal('0')
    if paid_amount > total_due_amount:
        return JsonResponse({'success': False,
                             'message': 'Paid amount cannot be greater than due amount'},
                            status=400)

    remarks = (data.get('remarks') or '').strip()
    description = (data.get('description') or '').strip()

    payment_method = (data.get('payment_method') or 'cash').strip()
    valid_methods = {m[0] if isinstance(m, (tuple, list)) else m
                     for m in DuePayment.PAYMENT_METHODS}
    if payment_method not in valid_methods:
        payment_method = 'cash'

    # ── Save ──────────────────────────────────
    try:
        with transaction.atomic():
            due = Due.objects.create(
                customer=customer,
                amount=total_due_amount,
                description=description,
                due_date=date_val,
                expected_date=expected_date,
                remarks=remarks,
            )

            DueItem.objects.bulk_create([
                DueItem(
                    due=due,
                    product_name=it['product_name'],
                    qty=it['qty'],
                    price=it['price'],
                    total=it['total'],
                ) for it in clean_items
            ])

            if paid_amount > 0:
                DuePayment.objects.create(
                    customer=customer,
                    due=due,
                    amount=paid_amount,
                    payment_method=payment_method,
                    note='Initial payment (Due Entry)',
                    paid_at=timezone.now(),
                )

            due.refresh_from_db()
            remaining = due.remaining
    except Exception:
        logger.exception('due_save failed for customer %s', customer_id)
        return JsonResponse({'success': False,
                             'message': 'Save failed. Try again.'}, status=400)

    return JsonResponse({
        'success': True,
        'message': f'Due Amount saved successfully. Due: {due.id}, Amount: ৳{due.amount}',
        'due': {
            'id': due.id,
            'amount': float(due.amount),
            'paid': float(paid_amount),
            'remaining': float(remaining),
            'customer_id': customer.customer_id,
            'customer_name': customer.name,
        },
    })


# ══════════════════════════════════════════════════════════════
# SEQUENCE SYNCHRONIZATION (PostgreSQL)
# ══════════════════════════════════════════════════════════════
def sync_all_sequences():
    """Reset every PostgreSQL sequence to MAX(id) of its table.

    Call this ONCE after any backup import / bulk data load.
    Safe to call on SQLite/MySQL — it silently does nothing there.
    """
    if connection.vendor != 'postgresql':
        logger.info('sync_all_sequences: skipped (vendor=%s)', connection.vendor)
        return

    # All project tables that use an integer `id` primary key
    tables = [
        # Warranty
        'warranty_supplier', 'warranty_courier', 'warranty_warranty',
        'warranty_dispatch', 'warranty_dispatchitem',
        # Due
        'due_customer', 'due_due', 'due_dueitem', 'due_duepayment',
        # Operations
        'operations_staff', 'operations_attendance',
        'operations_salarypayment', 'operations_expense',
        'operations_expensecategory',
    ]

    with connection.cursor() as cursor:
        for table in tables:
            try:
                cursor.execute(
                    "SELECT setval(pg_get_serial_sequence(%s, 'id'), "
                    "COALESCE((SELECT MAX(id) FROM " + table + "), 1), true)",
                    [table]
                )
            except Exception as e:
                logger.warning('Sequence sync skipped for %s: %s', table, e)

    logger.info('sync_all_sequences: completed for %d tables', len(tables))


# Backwards-compatible alias
_sync_sequences = sync_all_sequences