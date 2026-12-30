# due/views/ledger_views.py

import csv
from datetime import timedelta, datetime, time, date

from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Q, Sum
from django.http import JsonResponse, HttpResponse
from django.shortcuts import get_object_or_404, render
from django.utils import timezone

from due.models import Customer, Due, DueItem, DuePayment


# ============================================================
# DATE HELPERS
# ============================================================
def _to_datetime(val):
    """Return an offset-aware datetime for safe sorting."""
    if val is None:
        base = datetime.combine(date.min, time.min)
        return timezone.make_aware(base)
    if isinstance(val, datetime):
        if timezone.is_naive(val):
            return timezone.make_aware(val)
        return val
    if isinstance(val, date):
        naive = datetime.combine(val, time.min)
        return timezone.make_aware(naive)
    base = datetime.combine(date.min, time.min)
    return timezone.make_aware(base)


def _due_date(d):
    """Return the correct 'due entry' date from Due model (as datetime)."""
    raw = getattr(d, 'due_date', None) or d.created_at
    return _to_datetime(raw)


def _payment_date(p):
    """Return the correct 'payment/collection' date from DuePayment model."""
    raw = getattr(p, 'payment_date', None) or p.paid_at
    return _to_datetime(raw)


def _build_due_description(d):
    """Build a human description for a Due row.

    - If the Due has DueItem rows → show product names.
    - If there is a direct amount (no items) → show 'Direct Due'.
    - If both exist (items + extra direct amount) → show both.
    - Fall back to the user-supplied `description` / `remarks` if present.
    """
    items = list(d.items.all())
    product_names = [it.product_name for it in items if it.product_name]

    # Total of items (stored in DueItem.total)
    items_total = sum((it.total or 0) for it in items)

    # Direct amount = due.amount minus items_total (if any)
    try:
        direct_amount = (d.amount or 0) - items_total
    except TypeError:
        direct_amount = 0

    parts = []

    if product_names:
        parts.append('Product: ' + ', '.join(product_names))

    if direct_amount and direct_amount > 0:
        parts.append(f'Direct Due ৳{direct_amount:.2f}')

    if parts:
        desc = ' + '.join(parts)
    else:
        # Fallback — user description / remarks / generic label
        desc = (d.description or d.remarks or 'Due entry').strip()

    # Optional: append user note if present and different
    extra = (d.remarks or '').strip()
    if extra and extra not in desc:
        desc = f"{desc} — {extra}"

    return desc


# ============================================================
# LEDGER LIST
# ============================================================
@login_required
def ledger_list(request):
    query = request.GET.get('q', '').strip()
    period = request.GET.get('period', 'all').strip()
    balance = request.GET.get('balance', 'all').strip()

    customers = Customer.objects.all()

    if query:
        customers = customers.filter(
            Q(name__icontains=query) |
            Q(customer_id__icontains=query) |
            Q(phone__icontains=query) |
            Q(address__icontains=query)
        )

    now = timezone.now()
    if period == 'week':
        customers = customers.filter(created_at__gte=now - timedelta(days=7))
    elif period == 'month':
        customers = customers.filter(created_at__gte=now - timedelta(days=30))
    elif period == 'year':
        customers = customers.filter(created_at__gte=now - timedelta(days=365))

    all_customers = Customer.objects.all()
    total_customers = all_customers.count()

    total_due_amount = Due.objects.aggregate(t=Sum('amount'))['t'] or 0
    total_paid_amount = DuePayment.objects.aggregate(t=Sum('amount'))['t'] or 0
    total_outstanding = total_due_amount - total_paid_amount

    due_customers_count = 0
    clear_customers_count = 0
    for c in all_customers:
        if c.total_due > 0:
            due_customers_count += 1
        else:
            clear_customers_count += 1

    if balance in ('due', 'clear'):
        filtered_ids = []
        for c in customers:
            if balance == 'due' and c.total_due > 0:
                filtered_ids.append(c.id)
            elif balance == 'clear' and c.total_due <= 0:
                filtered_ids.append(c.id)
        customers = Customer.objects.filter(id__in=filtered_ids)

    customers = customers.order_by('-created_at')

    paginator = Paginator(customers, 10)
    page_obj = paginator.get_page(request.GET.get('page'))

    for c in page_obj:
        c.computed_due = c.total_due
        c.computed_paid = c.total_paid

    context = {
        'page_obj': page_obj,
        'query': query,
        'period': period,
        'balance': balance,
        'total_customers': total_customers,
        'total_due_amount': total_due_amount,
        'total_paid_amount': total_paid_amount,
        'total_outstanding': total_outstanding,
        'due_customers_count': due_customers_count,
        'clear_customers_count': clear_customers_count,
    }
    return render(request, 'due/ledger_list.html', context)


# ============================================================
# LEDGER DETAIL — JSON (for View modal)
# ============================================================
@login_required
def ledger_detail(request, pk):
    customer = get_object_or_404(Customer, pk=pk)

    transactions = []

    # ✅ Due — _due_date() ব্যবহার
    for d in customer.dues.all().prefetch_related('items').order_by('created_at'):
        tx_date = _due_date(d)
        transactions.append({
            'type': 'due',
            'date': tx_date,
            'date_str': tx_date.strftime('%d %b %Y'),
            'ref': f"Due #{d.id}" + (f" · {d.invoice_ref}" if d.invoice_ref else ''),
            'description': _build_due_description(d),
            'debit': float(d.amount),
            'credit': 0.0,
            'due_id': d.id,
        })

    # ✅ Payment — _payment_date() ব্যবহার
    for p in customer.payments.all().order_by('paid_at'):
        tx_date = _payment_date(p)
        transactions.append({
            'type': 'payment',
            'date': tx_date,
            'date_str': tx_date.strftime('%d %b %Y'),
            'ref': f"Payment #{p.id}" + (f" · {p.get_payment_method_display()}" if p.payment_method else ''),
            'description': p.note or 'Payment received',
            'debit': 0.0,
            'credit': float(p.amount),
            'payment_id': p.id,
        })

    transactions.sort(key=lambda t: _to_datetime(t['date']))

    running = 0.0
    ledger_rows = []
    for t in transactions:
        running += t['debit'] - t['credit']
        ledger_rows.append({
            'type': t['type'],
            'date': t['date_str'],
            'ref': t['ref'],
            'description': t['description'],
            'debit': t['debit'],
            'credit': t['credit'],
            'balance': round(running, 2),
            'due_id': t.get('due_id'),
            'payment_id': t.get('payment_id'),
        })

    return JsonResponse({
        'success': True,
        'customer': {
            'id': customer.pk,
            'customer_id': customer.customer_id,
            'name': customer.name,
            'phone': customer.phone,
            'address': customer.address or '',
            'created_at': customer.created_at.strftime('%d %b %Y, %I:%M %p'),
            'total_due': float(customer.total_due),
            'total_paid': float(customer.total_paid),
            'due_count': customer.dues.count(),
            'payment_count': customer.payments.count(),
            'ledger': ledger_rows,
        },
    })


# ============================================================
# LEDGER CUSTOMER SEARCH
# ============================================================
@login_required
def ledger_customer_search(request):
    q = (request.GET.get('q') or '').strip()

    qs = Customer.objects.all()
    if q:
        qs = qs.filter(
            Q(name__icontains=q) |
            Q(customer_id__icontains=q) |
            Q(phone__icontains=q)
        )
    qs = qs.order_by('name')[:300]

    customers = []
    for c in qs:
        customers.append({
            'id': c.pk,
            'customer_id': c.customer_id,
            'name': c.name,
            'phone': c.phone,
            'total_due': float(c.total_due),
        })

    return JsonResponse({'success': True, 'customers': customers})


# ============================================================
# LEDGER CUSTOMER EXPORT — CSV (single customer)
# ============================================================
@login_required
def ledger_customer_export(request, pk):
    customer = get_object_or_404(Customer, pk=pk)

    transactions = []
    for d in customer.dues.all().prefetch_related('items').order_by('created_at'):
        transactions.append({
            'type': 'due', 'date': _due_date(d),
            'ref': f"Due #{d.id}" + (f" · {d.invoice_ref}" if d.invoice_ref else ''),
            'description': _build_due_description(d),
            'debit': float(d.amount), 'credit': 0.0,
        })
    for p in customer.payments.all().order_by('paid_at'):
        transactions.append({
            'type': 'payment', 'date': _payment_date(p),
            'ref': f"Payment #{p.id} · {p.get_payment_method_display()}",
            'description': p.note or 'Payment received',
            'debit': 0.0, 'credit': float(p.amount),
        })

    transactions.sort(key=lambda t: _to_datetime(t['date']))

    running = 0.0
    rows = []
    for t in transactions:
        running += t['debit'] - t['credit']
        rows.append([
            t['date'].strftime('%Y-%m-%d'),
            t['ref'],
            t['description'],
            f"{t['debit']:.2f}" if t['debit'] else '',
            f"{t['credit']:.2f}" if t['credit'] else '',
            f"{running:.2f}",
        ])

    response = HttpResponse(content_type='text/csv')
    response['Content-Disposition'] = f'attachment; filename="ledger_{customer.customer_id}.csv"'
    writer = csv.writer(response)
    writer.writerow([f"Customer: {customer.name} ({customer.customer_id})"])
    writer.writerow([f"Phone: {customer.phone}"])
    if customer.address:
        writer.writerow([f"Address: {customer.address}"])
    writer.writerow([])
    writer.writerow(['Date', 'Reference', 'Description', 'Debit', 'Credit', 'Balance'])
    for r in rows:
        writer.writerow(r)
    writer.writerow([])
    writer.writerow(['', '', 'Outstanding', '', '', f"{running:.2f}"])
    return response


# ============================================================
# LEDGER PRINT
# ============================================================
@login_required
def ledger_customer_print(request, pk):
    customer = get_object_or_404(Customer, pk=pk)

    transactions = []
    for d in customer.dues.all().prefetch_related('items').order_by('created_at'):
        transactions.append({
            'type': 'due', 'date': _due_date(d),
            'ref': f"Due #{d.id}" + (f" · {d.invoice_ref}" if d.invoice_ref else ''),
            'description': _build_due_description(d),
            'debit': float(d.amount), 'credit': 0.0,
        })
    for p in customer.payments.all().order_by('paid_at'):
        transactions.append({
            'type': 'payment', 'date': _payment_date(p),
            'ref': f"Payment #{p.id} · {p.get_payment_method_display()}",
            'description': p.note or 'Payment received',
            'debit': 0.0, 'credit': float(p.amount),
        })

    transactions.sort(key=lambda t: _to_datetime(t['date']))

    running = 0.0
    rows = []
    for t in transactions:
        running += t['debit'] - t['credit']
        rows.append({
            'date': t['date'].strftime('%d %b %Y'),
            'type': t['type'],
            'ref': t['ref'],
            'description': t['description'],
            'debit': t['debit'],
            'credit': t['credit'],
            'balance': round(running, 2),
        })

    context = {
        'customer': customer,
        'rows': rows,
        'total_debit': sum(r['debit'] for r in rows),
        'total_credit': sum(r['credit'] for r in rows),
        'outstanding': round(running, 2),
        'printed_at': timezone.now().strftime('%d %b %Y, %I:%M %p'),
    }
    return render(request, 'due/ledger_print.html', context)


# ============================================================
# LEDGER EXPORT — Excel + CSV (list-level)
# ============================================================
@login_required
def ledger_export(request):
    fmt = request.GET.get('format', 'excel').lower()
    query = request.GET.get('q', '').strip()
    period = request.GET.get('period', 'all').strip()
    balance = request.GET.get('balance', 'all').strip()

    customers = Customer.objects.all()

    if query:
        customers = customers.filter(
            Q(name__icontains=query) |
            Q(customer_id__icontains=query) |
            Q(phone__icontains=query) |
            Q(address__icontains=query)
        )

    now = timezone.now()
    if period == 'week':
        customers = customers.filter(created_at__gte=now - timedelta(days=7))
    elif period == 'month':
        customers = customers.filter(created_at__gte=now - timedelta(days=30))
    elif period == 'year':
        customers = customers.filter(created_at__gte=now - timedelta(days=365))

    if balance in ('due', 'clear'):
        filtered_ids = []
        for c in customers:
            if balance == 'due' and c.total_due > 0:
                filtered_ids.append(c.id)
            elif balance == 'clear' and c.total_due <= 0:
                filtered_ids.append(c.id)
        customers = Customer.objects.filter(id__in=filtered_ids)

    customers = customers.order_by('-created_at')

    headers = ['Customer ID', 'Name', 'Phone', 'Total Due', 'Total Paid', 'Outstanding', 'Due Count', 'Payment Count', 'Created At']
    rows = []
    for c in customers:
        rows.append([
            c.customer_id,
            c.name,
            c.phone,
            float(c.total_due),
            float(c.total_paid),
            float(c.total_due),
            c.dues.count(),
            c.payments.count(),
            c.created_at.strftime('%Y-%m-%d %H:%M'),
        ])

    if fmt == 'csv':
        response = HttpResponse(content_type='text/csv')
        response['Content-Disposition'] = 'attachment; filename="ledger.csv"'
        writer = csv.writer(response)
        writer.writerow(headers)
        for row in rows:
            writer.writerow(row)
        return response

    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side

    wb = Workbook()
    ws = wb.active
    ws.title = 'Ledger'

    header_font = Font(bold=True, color='FFFFFF', size=11)
    header_fill = PatternFill(start_color='6366F1', end_color='6366F1', fill_type='solid')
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
            val = str(row[col_idx - 1]) if row[col_idx - 1] is not None else ''
            max_length = max(max_length, len(val))
        ws.column_dimensions[ws.cell(row=1, column=col_idx).column_letter].width = min(max_length + 3, 40)

    ws.freeze_panes = 'A2'

    response = HttpResponse(
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )
    response['Content-Disposition'] = 'attachment; filename="ledger.xlsx"'
    wb.save(response)
    return response