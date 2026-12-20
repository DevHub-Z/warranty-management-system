# due/views/customer_views.py

import csv
import json
import logging
from datetime import timedelta
from decimal import Decimal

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


# due/views/customer_views.py — উপরে যোগ করুন

import csv
import io
from openpyxl import load_workbook





logger = logging.getLogger(__name__)

PAGE_SIZE = 25
MAX_EXPORT_ROWS = 5000

_ZERO = Value(Decimal('0'), output_field=DecimalField(max_digits=14, decimal_places=2))


# ============================================================
# HELPERS
# ============================================================
def _get_payload(request):
    """Return dict from JSON body or POST form data.

    Returns None if Content-Type is JSON but body is malformed.
    """
    ct = (request.content_type or '').lower()
    if 'application/json' in ct:
        try:
            return json.loads(request.body.decode('utf-8'))
        except Exception:
            return None
    return request.POST.dict()


def _paid_per_due_subquery():
    """Correlated subquery: total paid per Due.

    Uses the real `due_duepayment.amount` column — NOT a property.
    """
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


def _customer_due_subquery():
    """Correlated subquery: total remaining due for a Customer.

    `remaining` is a property, so we can't sum it directly. Instead we
    compute per-Due `amount - SUM(payments)` in SQL, then sum that per
    customer. Also works for dues with zero payments (paid = 0).
    """
    return Coalesce(
        Subquery(
            Due.objects
            .filter(customer=OuterRef('pk'))
            .values('customer')
            .annotate(
                total_due_amount=Sum(
                    F('amount') - Coalesce(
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
                )
            )
            .values('total_due_amount')[:1],
            output_field=DecimalField(max_digits=14, decimal_places=2),
        ),
        _ZERO,
    )


def _build_customer_queryset(request):
    """Filtered Customer queryset shared by list + export."""
    query = (request.GET.get('q') or '').strip()
    period = (request.GET.get('period') or 'all').strip()

    qs = Customer.objects.all()

    if query:
        qs = qs.filter(
            Q(customer_id__icontains=query)
            | Q(name__icontains=query)
            | Q(phone__icontains=query)
            | Q(address__icontains=query)
        )

    now = timezone.now()
    if period == 'week':
        qs = qs.filter(created_at__gte=now - timedelta(days=7))
    elif period == 'month':
        qs = qs.filter(created_at__gte=now - timedelta(days=30))
    elif period == 'year':
        qs = qs.filter(created_at__gte=now - timedelta(days=365))

    return qs, query, period


# ============================================================
# CUSTOMER LIST
# ============================================================
@login_required
def customer_list(request):
    customers, query, period = _build_customer_queryset(request)

    # ── Summary cards — GLOBAL (unfiltered) ────────────────────
    # Everything below uses real DB columns only:
    #   - Customer count: trivial
    #   - total_due:      Due.amount per customer, minus payments per due
    #   - total_collection: sum of every DuePayment.amount
    total_customers = Customer.objects.count()

    customers_with_due = Customer.objects.annotate(_due=_customer_due_subquery())
    due_customers = customers_with_due.filter(_due__gt=0).count()
    total_due = customers_with_due.aggregate(t=Sum('_due'))['t'] or Decimal('0')

    total_collection = (
        DuePayment.objects.aggregate(t=Sum('amount'))['t'] or Decimal('0')
    )

    # ── Pagination ─────────────────────────────────────────────
    paginator = Paginator(customers.order_by('-created_at', '-id'), PAGE_SIZE)
    page_obj = paginator.get_page(request.GET.get('page'))

    # Attach `total_due` to each row without 25 property-queries per page.
    # We annotate only the page's ids so we do one extra query total.
    page_ids = [c.pk for c in page_obj]
    if page_ids:
        due_map = dict(
            Customer.objects
            .filter(pk__in=page_ids)
            .annotate(_due=_customer_due_subquery())
            .values_list('pk', '_due')
        )
        for c in page_obj:
            c.computed_total_due = due_map.get(c.pk, Decimal('0'))
    else:
        for c in page_obj:
            c.computed_total_due = Decimal('0')

    context = {
        'page_obj': page_obj,
        'query': query,
        'period': period,
        'total_customers': total_customers,
        'due_customers': due_customers,
        'total_due': total_due,
        'total_collection': total_collection,
    }
    return render(request, 'due/customer_list.html', context)


# ============================================================
# ADD CUSTOMER — AJAX
# ============================================================
@login_required
@require_POST
def customer_add(request):
    data = _get_payload(request)
    if data is None:
        return JsonResponse(
            {'success': False, 'error': 'Invalid JSON data.', 'message': 'Invalid JSON data.'},
            status=400,
        )

    name = (data.get('name') or '').strip()
    phone = (data.get('phone') or '').strip()
    address = (data.get('address') or '').strip()

    if not name:
        return JsonResponse(
            {'success': False, 'error': 'Customer name is required.', 'message': 'Customer name is required.'},
            status=400,
        )
    if not phone:
        return JsonResponse(
            {'success': False, 'error': 'Phone number is required.', 'message': 'Phone number is required.'},
            status=400,
        )

    if Customer.objects.filter(phone=phone).exists():
        return JsonResponse(
            {'success': False, 'error': 'This phone number already exists.', 'message': 'This phone number already exists.'},
            status=400,
        )

    try:
        customer = Customer.objects.create(
            name=name,
            phone=phone,
            address=address or None,
        )
    except Exception:
        logger.exception('customer_add failed phone=%s', phone)
        return JsonResponse(
            {'success': False, 'error': 'Save failed. Please try again.', 'message': 'Save failed.'},
            status=400,
        )

    return JsonResponse({
        'success': True,
        'message': f"Customer '{customer.name}' added successfully.",
        'customer': {
            'id': customer.pk,
            'customer_id': customer.customer_id,
            'name': customer.name,
            'phone': customer.phone,
            'address': customer.address or '',
        },
    })


# ============================================================
# EDIT CUSTOMER — AJAX
# ============================================================
@login_required
@require_POST
def customer_edit(request, pk):
    customer = get_object_or_404(Customer, pk=pk)
    data = _get_payload(request)
    if data is None:
        return JsonResponse(
            {'success': False, 'error': 'Invalid JSON data.', 'message': 'Invalid JSON data.'},
            status=400,
        )

    name = (data.get('name') or '').strip()
    phone = (data.get('phone') or '').strip()
    address = (data.get('address') or '').strip()

    if not name:
        return JsonResponse(
            {'success': False, 'error': 'Customer name is required.', 'message': 'Customer name is required.'},
            status=400,
        )
    if not phone:
        return JsonResponse(
            {'success': False, 'error': 'Phone number is required.', 'message': 'Phone number is required.'},
            status=400,
        )

    if Customer.objects.filter(phone=phone).exclude(pk=pk).exists():
        return JsonResponse(
            {'success': False, 'error': 'This phone number already exists.', 'message': 'This phone number already exists.'},
            status=400,
        )

    customer.name = name
    customer.phone = phone
    customer.address = address or None
    customer.save()

    return JsonResponse({
        'success': True,
        'message': f"Customer '{customer.name}' updated.",
    })


# ============================================================
# DELETE CUSTOMER — AJAX
# ============================================================
@login_required
@require_POST
def customer_delete(request, pk):
    customer = get_object_or_404(Customer, pk=pk)
    name = customer.name

    try:
        with transaction.atomic():
            customer.delete()
    except Exception:
        logger.exception('customer_delete failed pk=%s', pk)
        return JsonResponse(
            {
                'success': False,
                'error': 'Cannot delete — customer has related dues/payments.',
                'message': 'Delete failed.',
            },
            status=400,
        )

    return JsonResponse({
        'success': True,
        'message': f"Customer '{name}' deleted.",
    })


# ============================================================
# CUSTOMER DETAIL — JSON
# ============================================================
@login_required
def customer_detail(request, pk):
    customer = get_object_or_404(Customer, pk=pk)

    dues_qs = (
        customer.dues
        .annotate(_paid=_paid_per_due_subquery())
        .order_by('-created_at')[:10]
    )

    dues_data = []
    for d in dues_qs:
        paid = d._paid
        dues_data.append({
            'id': d.pk,
            'invoice_ref': d.invoice_ref or '—',
            'amount': float(d.amount),
            'paid': float(paid),
            'remaining': float(d.amount - paid),
            'due_date': d.due_date.strftime('%d %b %Y') if d.due_date else '—',
            'description': d.description or '',
            'created_at': d.created_at.strftime('%d %b %Y') if d.created_at else '',
        })

    # Compute aggregate totals in SQL, not via properties.
    due_annotated = Customer.objects.filter(pk=pk).annotate(
        _due=_customer_due_subquery(),
        _paid=Coalesce(
            Subquery(
                DuePayment.objects
                .filter(customer=OuterRef('pk'))
                .values('customer')
                .annotate(total=Sum('amount'))
                .values('total')[:1],
                output_field=DecimalField(max_digits=14, decimal_places=2),
            ),
            _ZERO,
        ),
    ).first()

    total_due = due_annotated._due if due_annotated else Decimal('0')
    total_paid = due_annotated._paid if due_annotated else Decimal('0')

    return JsonResponse({
        'success': True,
        'customer': {
            'id': customer.pk,
            'customer_id': customer.customer_id,
            'name': customer.name,
            'phone': customer.phone,
            'address': customer.address or '',
            'created_at': customer.created_at.strftime('%d %b %Y, %I:%M %p') if customer.created_at else '',
            'total_due': float(total_due),
            'total_paid': float(total_paid),
            'dues': dues_data,
            'due_count': customer.dues.count(),
        },
    })


# ============================================================
# EXPORT — Excel + CSV
# ============================================================
@login_required
def customer_export(request):
    fmt = (request.GET.get('format') or 'excel').lower()
    if fmt not in ('excel', 'csv'):
        fmt = 'excel'

    customers, _query, _period = _build_customer_queryset(request)
    customers = (
        customers
        .annotate(_due=_customer_due_subquery())
        .order_by('-created_at', '-id')
    )

    row_count = customers.count()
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
        'Customer ID', 'Name', 'Phone', 'Address',
        'Total Due', 'Total Paid', 'Created At',
    ]
    rows = []
    for c in customers:
        # `total_paid` per customer = sum of payments linked via DuePayment.customer
        paid = (
            DuePayment.objects
            .filter(customer=c)
            .aggregate(t=Sum('amount'))['t']
            or Decimal('0')
        )
        rows.append([
            c.customer_id,
            c.name,
            c.phone,
            c.address or '',
            float(c._due or 0),
            float(paid or 0),
            c.created_at.strftime('%Y-%m-%d %H:%M') if c.created_at else '',
        ])

    stamp = timezone.localdate().isoformat()

    # ── CSV ─────────────────────────────────────────────────
    if fmt == 'csv':
        response = HttpResponse(content_type='text/csv; charset=utf-8')
        response['Content-Disposition'] = (
            f'attachment; filename="customers_{stamp}.csv"'
        )
        writer = csv.writer(response)
        writer.writerow(headers)
        writer.writerows(rows)
        return response

    # ── Excel ───────────────────────────────────────────────
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    except ImportError:
        logger.exception('customer_export: openpyxl not installed')
        return JsonResponse(
            {
                'success': False,
                'message': 'Excel export unavailable (openpyxl missing). Use CSV.',
            },
            status=500,
        )

    wb = Workbook()
    ws = wb.active
    ws.title = 'Customers'

    header_font = Font(bold=True, color='FFFFFF', size=11)
    header_fill = PatternFill(
        start_color='4F46E5', end_color='4F46E5', fill_type='solid'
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
        f'attachment; filename="customers_{stamp}.xlsx"'
    )
    wb.save(response)
    return response


# ============================================================
# CUSTOMER IMPORT — Excel / CSV
# ============================================================
@login_required
def customer_import(request):
    """Page for importing customers from Excel/CSV."""
    return render(request, 'due/customer_import.html')


@login_required
@require_POST
def customer_import_process(request):
    """Process uploaded Excel/CSV file."""
    if 'file' not in request.FILES:
        return JsonResponse({'success': False, 'error': 'No file uploaded.'})

    file = request.FILES['file']
    name = (file.name or '').lower()

    # Validate extension
    if not (name.endswith('.xlsx') or name.endswith('.csv')):
        return JsonResponse({
            'success': False,
            'error': 'Only .xlsx or .csv files are allowed.'
        })

    try:
        rows = []
        if name.endswith('.xlsx'):
            wb = load_workbook(file, read_only=True, data_only=True)
            ws = wb.active
            for row in ws.iter_rows(values_only=True):
                rows.append(row)
        else:
            # CSV
            raw = file.read().decode('utf-8-sig')
            reader = csv.reader(io.StringIO(raw))
            for row in reader:
                rows.append(row)
    except Exception as e:
        return JsonResponse({
            'success': False,
            'error': f'Failed to read file: {str(e)}'
        })

    if not rows:
        return JsonResponse({'success': False, 'error': 'File is empty.'})

    # ── Identify header row ──
    header = [str(c).strip().lower() if c is not None else '' for c in rows[0]]

    # Try to find columns by header name (flexible)
    def find_col(keys):
        for k in keys:
            for i, h in enumerate(header):
                if k in h:
                    return i
        return None

    name_col = find_col(['name', 'customer', 'নাম'])
    phone_col = find_col(['phone', 'mobile', 'contact', 'ফোন'])
    address_col = find_col(['address', 'ঠিকানা'])

    if name_col is None or phone_col is None:
        return JsonResponse({
            'success': False,
            'error': 'Header must contain at least "Name" and "Phone" columns.'
        })

    # ── Process rows ──
    added = 0
    skipped_duplicates = 0
    skipped_invalid = 0
    errors = []

    for idx, row in enumerate(rows[1:], start=2):   # start=2 (1-based, header skipped)
        try:
            # Get values
            name_val = row[name_col] if name_col is not None and name_col < len(row) else None
            phone_val = row[phone_col] if phone_col is not None and phone_col < len(row) else None
            address_val = row[address_col] if address_col is not None and address_col < len(row) else None

            # Stringify + trim
            cname = str(name_val).strip() if name_val is not None else ''
            cphone = str(phone_val).strip() if phone_val is not None else ''
            caddress = str(address_val).strip() if address_val is not None else ''

            # For Excel phone numbers can be floats like 1712345678.0
            if cphone.endswith('.0'):
                cphone = cphone[:-2]

            if not cname or not cphone:
                skipped_invalid += 1
                errors.append(f"Row {idx}: Missing name or phone")
                continue

            # Duplicate check
            if Customer.objects.filter(phone=cphone).exists():
                skipped_duplicates += 1
                continue

            Customer.objects.create(
                name=cname,
                phone=cphone,
                address=caddress or None,
            )
            added += 1

        except Exception as e:
            skipped_invalid += 1
            errors.append(f"Row {idx}: {str(e)}")

    return JsonResponse({
        'success': True,
        'added': added,
        'skipped_duplicates': skipped_duplicates,
        'skipped_invalid': skipped_invalid,
        'errors': errors[:20],   # limit error list
        'message': f"Import complete: {added} added, {skipped_duplicates} duplicates skipped, {skipped_invalid} invalid.",
    })


# due/views/customer_views.py

@login_required
def customer_import_template(request):
    """Download sample Excel template."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment

    wb = Workbook()
    ws = wb.active
    ws.title = 'Customers'

    headers = ['Name', 'Phone', 'Address']
    ws.append(headers)
    for cell in ws[1]:
        cell.font = Font(bold=True, color='FFFFFF', size=11)
        cell.fill = PatternFill(start_color='4F46E5', end_color='4F46E5', fill_type='solid')
        cell.alignment = Alignment(horizontal='center')

    ws.append(['Rahim Uddin', '01712345678', 'Dhaka'])
    ws.append(['Karim Mia', '01812345678', 'Chittagong'])

    ws.column_dimensions['A'].width = 25
    ws.column_dimensions['B'].width = 20
    ws.column_dimensions['C'].width = 40

    response = HttpResponse(
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )
    response['Content-Disposition'] = 'attachment; filename="customer_import_template.xlsx"'
    wb.save(response)
    return response