# due/views/customer_views.py

import csv
import io
import json
import logging
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.decorators import login_required
from django.core.files.storage import default_storage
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

from openpyxl import load_workbook

from due.models import Customer, Due, DuePayment


logger = logging.getLogger(__name__)

PAGE_SIZE = 25
MAX_EXPORT_ROWS = 5000

_ZERO = Value(Decimal('0'), output_field=DecimalField(max_digits=14, decimal_places=2))


# ============================================================
# HELPERS
# ============================================================
def _get_payload(request):
    ct = (request.content_type or '').lower()
    if 'application/json' in ct:
        try:
            return json.loads(request.body.decode('utf-8'))
        except Exception:
            return None
    return request.POST.dict()


def _normalize_phone(raw):
    """
    Excel/CSV থেকে আসা phone normalize করে যাতে 선행 '0' না হারায়।

    - None/খালি → ''
    - float string '1712345678.0' → '1712345678'
    - space/dash/bracket সরিয়ে দেয়
    - '+880...' / '880...' → '0...'
    - 10 digit number (0 ছাড়া) → '0' prefix যোগ
    """
    if raw is None:
        return ''
    s = str(raw).strip()
    if not s:
        return ''

    # Excel float suffix
    if s.endswith('.0'):
        s = s[:-2]

    # space, dash, bracket সরান
    s = s.replace(' ', '').replace('-', '').replace('(', '').replace(')', '')

    # +880 / 880 → 0
    if s.startswith('+880'):
        s = '0' + s[4:]
    elif s.startswith('880') and len(s) >= 13:
        s = '0' + s[3:]

    # 10 digit → 0 prefix
    if s.isdigit() and len(s) == 10:
        s = '0' + s

    return s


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


def _customer_due_subquery():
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


SORT_MAP = {
    'created_desc': '-created_at',
    'created_asc': 'created_at',
    'name_asc': 'name',
    'name_desc': '-name',
    'phone_asc': 'phone',
    'phone_desc': '-phone',
    'customer_id_asc': 'customer_id',
    'customer_id_desc': '-customer_id',
}


def _build_customer_queryset(request):
    """Filtered + sorted Customer queryset shared by list + export."""
    query = (request.GET.get('q') or '').strip()
    period = (request.GET.get('period') or 'all').strip()
    sort = (request.GET.get('sort') or 'created_desc').strip()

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

    order_field = SORT_MAP.get(sort, '-created_at')
    qs = qs.order_by(order_field, '-id')

    return qs, query, period, sort


# ============================================================
# CUSTOMER LIST
# ============================================================
@login_required
def customer_list(request):
    customers, query, period, sort = _build_customer_queryset(request)

    total_customers = Customer.objects.count()

    customers_with_due = Customer.objects.annotate(_due=_customer_due_subquery())
    due_customers = customers_with_due.filter(_due__gt=0).count()
    total_due = customers_with_due.aggregate(t=Sum('_due'))['t'] or Decimal('0')

    total_collection = (
        DuePayment.objects.aggregate(t=Sum('amount'))['t'] or Decimal('0')
    )

    paginator = Paginator(customers, PAGE_SIZE)
    page_obj = paginator.get_page(request.GET.get('page'))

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
        'sort': sort,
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
    phone = _normalize_phone(data.get('phone'))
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
    phone = _normalize_phone(data.get('phone'))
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

    customers, _query, _period, _sort = _build_customer_queryset(request)
    customers = customers.annotate(_due=_customer_due_subquery())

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

    if fmt == 'csv':
        response = HttpResponse(content_type='text/csv; charset=utf-8')
        response['Content-Disposition'] = (
            f'attachment; filename="customers_{stamp}.csv"'
        )
        writer = csv.writer(response)
        writer.writerow(headers)
        writer.writerows(rows)
        return response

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
    return render(request, 'due/customer_import.html')


@login_required
@require_POST
def customer_import_preview(request):
    """Preview — ফাইল পড়ে দেখায় কী কী হবে, DB-তে কিছুই লেখা হয় না।"""
    if 'file' not in request.FILES:
        return JsonResponse({'success': False, 'error': 'No file uploaded.'})

    file = request.FILES['file']
    name = (file.name or '').lower()

    if not (name.endswith('.xlsx') or name.endswith('.csv')):
        return JsonResponse({
            'success': False, 'error': 'Only .xlsx or .csv files are allowed.'
        })

    try:
        rows = []
        if name.endswith('.xlsx'):
            wb = load_workbook(file, read_only=True, data_only=True)
            ws = wb.active
            for row in ws.iter_rows(values_only=True):
                rows.append(row)
        else:
            raw = file.read().decode('utf-8-sig')
            reader = csv.reader(io.StringIO(raw))
            for row in reader:
                rows.append(row)
    except Exception as e:
        return JsonResponse({'success': False, 'error': f'Failed to read file: {e}'})

    if not rows:
        return JsonResponse({'success': False, 'error': 'File is empty.'})

    header = [str(c).strip().lower() if c is not None else '' for c in rows[0]]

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

    will_add = []
    will_skip_duplicate = []
    will_skip_invalid = []
    seen_phones = {}

    for idx, row in enumerate(rows[1:], start=2):
        try:
            name_val = row[name_col] if name_col < len(row) else None
            phone_val = row[phone_col] if phone_col < len(row) else None
            address_val = row[address_col] if address_col is not None and address_col < len(row) else None

            cname = str(name_val).strip() if name_val is not None else ''
            cphone = _normalize_phone(phone_val)
            caddress = str(address_val).strip() if address_val is not None else ''

            if not cname or not cphone:
                will_skip_invalid.append({
                    "row": idx, "name": cname, "phone": cphone,
                    "reason": "Name অথবা Phone খালি",
                })
                continue

            if Customer.objects.filter(phone=cphone).exists():
                will_skip_duplicate.append({
                    "row": idx, "name": cname, "phone": cphone,
                    "reason": "Phone DB-তে আগেই আছে",
                })
                continue

            if cphone in seen_phones:
                will_skip_duplicate.append({
                    "row": idx, "name": cname, "phone": cphone,
                    "reason": f"একই ফাইলে row {seen_phones[cphone]}তেও আছে",
                })
                continue

            seen_phones[cphone] = idx
            will_add.append({
                "row": idx, "name": cname, "phone": cphone,
                "address": caddress,
            })

        except Exception as e:
            will_skip_invalid.append({
                "row": idx, "reason": f"Error: {e}",
            })

    tmp_name = default_storage.save(
        f'customer_uploads/{request.user.id}_{file.name}', file,
    )

    return JsonResponse({
        'success': True,
        'stored_file': tmp_name,
        'will_add': will_add,
        'will_skip_duplicate': will_skip_duplicate,
        'will_skip_invalid': will_skip_invalid,
        'total_rows': len(rows) - 1,
    })


@login_required
@require_POST
def customer_import_confirm(request):
    """Confirm — stored_file থেকে প্রকৃত import।"""
    stored_file = request.POST.get('stored_file')
    if not stored_file or not default_storage.exists(stored_file):
        return JsonResponse({'success': False, 'error': 'Stored file not found.'})

    try:
        with default_storage.open(stored_file, 'rb') as f:
            content = f.read()
    except Exception as e:
        return JsonResponse({'success': False, 'error': f'Read failed: {e}'})

    name = stored_file.lower()

    try:
        rows = []
        if name.endswith('.xlsx'):
            from io import BytesIO
            wb = load_workbook(BytesIO(content), read_only=True, data_only=True)
            ws = wb.active
            for row in ws.iter_rows(values_only=True):
                rows.append(row)
        else:
            raw = content.decode('utf-8-sig')
            reader = csv.reader(io.StringIO(raw))
            for row in reader:
                rows.append(row)
    except Exception as e:
        return JsonResponse({'success': False, 'error': f'Read failed: {e}'})

    if not rows:
        return JsonResponse({'success': False, 'error': 'File empty.'})

    header = [str(c).strip().lower() if c is not None else '' for c in rows[0]]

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
        return JsonResponse({'success': False, 'error': 'Header must contain Name and Phone.'})

    added = 0
    skipped_duplicates = 0
    skipped_invalid = 0
    errors = []
    seen_phones = set()

    for idx, row in enumerate(rows[1:], start=2):
        try:
            name_val = row[name_col] if name_col < len(row) else None
            phone_val = row[phone_col] if phone_col < len(row) else None
            address_val = row[address_col] if address_col is not None and address_col < len(row) else None

            cname = str(name_val).strip() if name_val is not None else ''
            cphone = _normalize_phone(phone_val)
            caddress = str(address_val).strip() if address_val is not None else ''

            if not cname or not cphone:
                skipped_invalid += 1
                errors.append(f"Row {idx}: Name বা Phone খালি")
                continue

            if Customer.objects.filter(phone=cphone).exists() or cphone in seen_phones:
                skipped_duplicates += 1
                continue

            seen_phones.add(cphone)
            Customer.objects.create(name=cname, phone=cphone, address=caddress or None)
            added += 1

        except Exception as e:
            skipped_invalid += 1
            errors.append(f"Row {idx}: {e}")

    try:
        default_storage.delete(stored_file)
    except Exception:
        pass

    return JsonResponse({
        'success': True,
        'added': added,
        'skipped_duplicates': skipped_duplicates,
        'skipped_invalid': skipped_invalid,
        'errors': errors[:20],
    })


@login_required
@require_POST
def customer_import_process(request):
    """Legacy endpoint — সরাসরি import (Preview ছাড়া)।"""
    if 'file' not in request.FILES:
        return JsonResponse({'success': False, 'error': 'No file uploaded.'})

    file = request.FILES['file']
    name = (file.name or '').lower()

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

    header = [str(c).strip().lower() if c is not None else '' for c in rows[0]]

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

    added = 0
    skipped_duplicates = 0
    skipped_invalid = 0
    errors = []
    seen_phones = set()

    for idx, row in enumerate(rows[1:], start=2):
        try:
            name_val = row[name_col] if name_col is not None and name_col < len(row) else None
            phone_val = row[phone_col] if phone_col is not None and phone_col < len(row) else None
            address_val = row[address_col] if address_col is not None and address_col < len(row) else None

            cname = str(name_val).strip() if name_val is not None else ''
            cphone = _normalize_phone(phone_val)
            caddress = str(address_val).strip() if address_val is not None else ''

            if not cname or not cphone:
                skipped_invalid += 1
                errors.append(f"Row {idx}: Missing name or phone")
                continue

            if Customer.objects.filter(phone=cphone).exists() or cphone in seen_phones:
                skipped_duplicates += 1
                continue

            seen_phones.add(cphone)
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
        'errors': errors[:20],
        'message': f"Import complete: {added} added, {skipped_duplicates} duplicates skipped, {skipped_invalid} invalid.",
    })


@login_required
def customer_import_template(request):
    """Download sample Excel template — Phone column Text format-এ।"""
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

    # Sample data — phone সঠিকভাবে string হিসেবে
    ws.append(['Rahim Uddin', '01712345678', 'Dhaka'])
    ws.append(['Karim Mia', '01812345678', 'Chittagong'])

    # ✅ Phone column (B) Text format — যাতে 선행 0 না হারায়
    for row in ws.iter_rows(min_row=2, min_col=2, max_col=2):
        for cell in row:
            cell.number_format = '@'

    ws.column_dimensions['A'].width = 25
    ws.column_dimensions['B'].width = 20
    ws.column_dimensions['C'].width = 40

    response = HttpResponse(
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )
    response['Content-Disposition'] = 'attachment; filename="customer_import_template.xlsx"'
    wb.save(response)
    return response