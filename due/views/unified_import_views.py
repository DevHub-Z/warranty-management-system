# due/views/unified_import_views.py

import csv
import io
import json
import logging
from datetime import datetime, time
from decimal import Decimal, InvalidOperation

from django.contrib.auth.decorators import login_required
from django.core.files.storage import default_storage
from django.db import transaction
from django.http import JsonResponse, HttpResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_POST

from openpyxl import load_workbook

from due.models import Customer, Due, DuePayment


logger = logging.getLogger(__name__)


# ============================================================
# HELPERS
# ============================================================
def _normalize_phone(raw):
    if raw is None:
        return ''
    s = str(raw).strip()
    if not s:
        return ''
    if s.endswith('.0'):
        s = s[:-2]
    s = s.replace(' ', '').replace('-', '').replace('(', '').replace(')', '')
    if s.startswith('+880'):
        s = '0' + s[4:]
    elif s.startswith('880') and len(s) >= 13:
        s = '0' + s[3:]
    if s.isdigit() and len(s) == 10:
        s = '0' + s
    return s


def _parse_decimal(val):
    if val is None:
        return None
    try:
        return Decimal(str(val).replace(',', '').strip())
    except (InvalidOperation, ValueError):
        return None


def _parse_date(val):
    if val is None:
        return None
    if hasattr(val, 'date'):
        return val.date()
    if hasattr(val, 'year'):
        return val
    s = str(val).strip()
    if not s:
        return None
    for fmt in ('%Y-%m-%d', '%d/%m/%Y', '%d-%m-%Y', '%Y/%m/%d'):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def _to_aware_datetime(date_val):
    if not date_val:
        return timezone.now()
    dt = datetime.combine(date_val, time.min)
    if timezone.is_naive(dt):
        dt = timezone.make_aware(dt, timezone.get_current_timezone())
    return dt


def _read_file(file_obj, filename):
    name = (filename or '').lower()
    rows = []
    if name.endswith('.xlsx'):
        wb = load_workbook(file_obj, read_only=True, data_only=True)
        ws = wb.active
        for row in ws.iter_rows(values_only=True):
            rows.append(row)
    elif name.endswith('.csv'):
        raw = file_obj.read().decode('utf-8-sig')
        reader = csv.reader(io.StringIO(raw))
        for row in reader:
            rows.append(row)
    else:
        raise ValueError('Only .xlsx or .csv files are allowed.')
    return rows


def _find_col(header, keys):
    for k in keys:
        for i, h in enumerate(header):
            if k in h:
                return i
    return None


def _resolve_customer(name, phone):
    """
    Resolve customer:
    1. Phone match (unique — most reliable)
    2. Name match (if single)
    Returns (customer, status, candidates)
    status: 'ok' | 'duplicate' | 'unmatched'
    """
    phone_norm = _normalize_phone(phone)

    # 1. Phone match
    if phone_norm:
        c = Customer.objects.filter(phone=phone_norm).first()
        if c:
            return c, 'ok', []

    # 2. Name match
    if name:
        matches = list(Customer.objects.filter(name__iexact=name))
        if len(matches) == 1:
            return matches[0], 'ok', []
        if len(matches) > 1:
            return None, 'duplicate', matches

    return None, 'unmatched', []


# ============================================================
# UNIFIED IMPORT PAGE
# ============================================================
@login_required
def unified_import(request):
    return render(request, 'due/unified_import.html')


# ============================================================
# UNIFIED IMPORT — PREVIEW
# ============================================================
@login_required
@require_POST
def unified_import_preview(request):
    if 'file' not in request.FILES:
        return JsonResponse({'success': False, 'error': 'No file uploaded.'})

    file = request.FILES['file']
    name = (file.name or '').lower()

    if not (name.endswith('.xlsx') or name.endswith('.csv')):
        return JsonResponse({'success': False, 'error': 'Only .xlsx or .csv allowed.'})

    try:
        rows = _read_file(file, name)
    except Exception as e:
        return JsonResponse({'success': False, 'error': f'Read failed: {e}'})

    if not rows:
        return JsonResponse({'success': False, 'error': 'File is empty.'})

    header = [str(c).strip().lower() if c is not None else '' for c in rows[0]]

    date_col = _find_col(header, ['date', 'তারিখ'])
    name_col = _find_col(header, ['name', 'customer', 'নাম'])
    phone_col = _find_col(header, ['phone', 'mobile', 'number', 'contact', 'ফোন', 'নম্বর'])
    type_col = _find_col(header, ['type', 'kind', 'ধরন'])
    details_col = _find_col(header, ['details', 'description', 'বিবরণ'])
    total_col = _find_col(header, ['total amount', 'total', 'মোট'])
    paid_col = _find_col(header, ['paid amount', 'paid'])
    due_col = _find_col(header, ['due amount', 'due'])
    amount_col = _find_col(header, ['amount', 'টাকা'])
    remarks_col = _find_col(header, ['remarks', 'note', 'মন্তব্য'])

    if name_col is None:
        return JsonResponse({'success': False, 'error': 'Header must contain a "Name" column.'})
    if type_col is None:
        return JsonResponse({'success': False, 'error': 'Header must contain a "Type" column (Due / Collection).'})

    will_add = []
    duplicates = []
    unmatched = []
    invalid = []
    summary = {'due_count': 0, 'payment_count': 0}

    for idx, row in enumerate(rows[1:], start=2):
        try:
            cname = str(row[name_col]).strip() if name_col < len(row) and row[name_col] is not None else ''
            cphone_raw = row[phone_col] if phone_col is not None and phone_col < len(row) else None
            cphone = _normalize_phone(cphone_raw)
            rtype = str(row[type_col]).strip().lower() if type_col < len(row) and row[type_col] is not None else ''
            rdate = _parse_date(row[date_col] if date_col is not None and date_col < len(row) else None)
            rdetails = str(row[details_col]).strip() if details_col is not None and details_col < len(row) and row[details_col] is not None else ''
            rtotal = _parse_decimal(row[total_col] if total_col is not None and total_col < len(row) else None)
            rpaid = _parse_decimal(row[paid_col] if paid_col is not None and paid_col < len(row) else None)
            rdue = _parse_decimal(row[due_col] if due_col is not None and due_col < len(row) else None)
            ramount = _parse_decimal(row[amount_col] if amount_col is not None and amount_col < len(row) else None)
            rremarks = str(row[remarks_col]).strip() if remarks_col is not None and remarks_col < len(row) and row[remarks_col] is not None else ''

            # ── Validate ──
            if not cname:
                invalid.append({'row': idx, 'name': '', 'reason': 'Name is empty'})
                continue

            if rtype not in ('due', 'collection', 'payment'):
                invalid.append({'row': idx, 'name': cname, 'reason': f"Type must be 'Due' or 'Collection' (got '{rtype}')"})
                continue

            if rtype == 'due':
                if rtotal is None or rtotal <= 0:
                    invalid.append({'row': idx, 'name': cname, 'reason': 'Total Amount must be > 0 for Due'})
                    continue
                if rdue is None or rdue < 0:
                    invalid.append({'row': idx, 'name': cname, 'reason': 'Due Amount must be >= 0'})
                    continue
            else:  # collection
                if ramount is None or ramount <= 0:
                    invalid.append({'row': idx, 'name': cname, 'reason': 'Amount must be > 0 for Collection'})
                    continue

            # ── Resolve customer ──
            customer, status, candidates = _resolve_customer(cname, cphone)

            row_data = {
                'row': idx,
                'name': cname,
                'phone': cphone,
                'type': rtype,
                'date': rdate.isoformat() if rdate else None,
                'details': rdetails,
                'remarks': rremarks,
            }

            if rtype == 'due':
                row_data['total'] = float(rtotal)
                row_data['paid'] = float(rpaid or 0)
                row_data['due'] = float(rdue)
            else:
                row_data['amount'] = float(ramount)

            if status == 'unmatched':
                row_data['reason'] = 'Customer not found'
                unmatched.append(row_data)
                continue

            if status == 'duplicate':
                row_data['candidates'] = [
                    {'id': c.id, 'customer_id': c.customer_id,
                     'name': c.name, 'phone': c.phone}
                    for c in candidates
                ]
                row_data['reason'] = f'Multiple customers named "{cname}" in DB. Please pick one.'
                duplicates.append(row_data)
                continue

            row_data['customer_id'] = customer.id
            row_data['customer_code'] = customer.customer_id
            row_data['customer_name'] = customer.name
            will_add.append(row_data)

            if rtype == 'due':
                summary['due_count'] += 1
            else:
                summary['payment_count'] += 1

        except Exception as e:
            invalid.append({'row': idx, 'name': cname if 'cname' in locals() else '', 'reason': f'Error: {e}'})

    tmp_name = default_storage.save(
        f'unified_imports/{request.user.id}_{file.name}', file,
    )

    preview_data = {
        'will_add': will_add,
        'duplicates': duplicates,
        'unmatched': unmatched,
        'invalid': invalid,
        'total_rows': len(rows) - 1,
    }
    preview_key = tmp_name + '.preview.json'
    default_storage.save(preview_key, io.BytesIO(json.dumps(preview_data).encode('utf-8')))

    return JsonResponse({
        'success': True,
        'stored_file': tmp_name,
        'preview_key': preview_key,
        'will_add': will_add,
        'duplicates': duplicates,
        'unmatched': unmatched,
        'invalid': invalid,
        'total_rows': len(rows) - 1,
        'summary': summary,
    })


# ============================================================
# UNIFIED IMPORT — CONFIRM
# ============================================================
@login_required
@require_POST
def unified_import_confirm(request):
    preview_key = request.POST.get('preview_key')
    stored_file = request.POST.get('stored_file')

    if not preview_key or not default_storage.exists(preview_key):
        return JsonResponse({'success': False, 'error': 'Preview data not found. Please preview again.'})

    try:
        with default_storage.open(preview_key, 'rb') as f:
            preview_data = json.loads(f.read().decode('utf-8'))
    except Exception as e:
        return JsonResponse({'success': False, 'error': f'Preview data read failed: {e}'})

    try:
        duplicate_resolutions = json.loads(request.POST.get('duplicate_resolutions') or '[]')
    except Exception:
        duplicate_resolutions = []
    dup_map = {int(d['row']): int(d['customer_id']) for d in duplicate_resolutions}

    will_add = preview_data.get('will_add', [])
    duplicates = preview_data.get('duplicates', [])

    added_dues = 0
    added_payments = 0
    skipped = 0
    errors = []

    def _process_row(r, customer, row_num):
        """Create Due or Payment for one row."""
        nonlocal added_dues, added_payments, skipped
        try:
            rtype = r['type']
            rdate = None
            if r.get('date'):
                try:
                    rdate = datetime.strptime(r['date'], '%Y-%m-%d').date()
                except ValueError:
                    rdate = None

            if rtype == 'due':
                rtotal = Decimal(str(r['total']))
                rpaid = Decimal(str(r.get('paid', 0)))

                due = Due.objects.create(
                    customer=customer,
                    amount=rtotal,
                    description=r.get('details') or None,
                    due_date=rdate,
                    remarks=r.get('remarks') or None,
                )
                added_dues += 1

                if rpaid > 0:
                    DuePayment.objects.create(
                        customer=customer,
                        due=due,
                        amount=rpaid,
                        note='Initial payment (import)',
                        paid_at=_to_aware_datetime(rdate),
                        payment_method='cash',
                    )
                    added_payments += 1
            else:
                ramount = Decimal(str(r['amount']))
                due = customer.dues.order_by('created_at').first()
                DuePayment.objects.create(
                    customer=customer,
                    due=due,
                    amount=ramount,
                    note=r.get('remarks') or 'Imported payment',
                    paid_at=_to_aware_datetime(rdate),
                    payment_method='cash',
                )
                added_payments += 1
        except Exception as e:
            skipped += 1
            errors.append(f"Row {row_num}: {e}")

    try:
        with transaction.atomic():
            # ── Will Add ──
            for r in will_add:
                customer = Customer.objects.filter(pk=r['customer_id']).first()
                if not customer:
                    skipped += 1
                    errors.append(f"Row {r['row']}: Customer not found")
                    continue
                _process_row(r, customer, r['row'])

            # ── Duplicates (user picked) ──
            for r in duplicates:
                row_num = r['row']
                if row_num not in dup_map:
                    skipped += 1
                    continue

                customer = Customer.objects.filter(pk=dup_map[row_num]).first()
                if not customer:
                    skipped += 1
                    errors.append(f"Row {row_num}: Selected customer not found")
                    continue
                _process_row(r, customer, row_num)

    except Exception as e:
        logger.exception('unified_import_confirm failed')
        return JsonResponse({'success': False, 'error': f'Import failed: {e}'})

    # Cleanup
    try:
        if stored_file and default_storage.exists(stored_file):
            default_storage.delete(stored_file)
    except Exception:
        pass
    try:
        if default_storage.exists(preview_key):
            default_storage.delete(preview_key)
    except Exception:
        pass

    return JsonResponse({
        'success': True,
        'added_dues': added_dues,
        'added_payments': added_payments,
        'skipped': skipped,
        'errors': errors[:30],
    })


# ============================================================
# UNIFIED IMPORT — TEMPLATE
# ============================================================
@login_required
def unified_import_template(request):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment

    wb = Workbook()
    ws = wb.active
    ws.title = 'Unified_Import'

    headers = [
        'Date', 'Name', 'Phone', 'Type', 'Details',
        'Total Amount', 'Paid Amount', 'Due Amount', 'Amount', 'Remarks',
    ]
    ws.append(headers)
    for cell in ws[1]:
        cell.font = Font(bold=True, color='FFFFFF', size=11)
        cell.fill = PatternFill(start_color='F97316', end_color='F97316', fill_type='solid')
        cell.alignment = Alignment(horizontal='center')

    # Sample rows
    ws.append(['2026-01-15', 'Rahim Uddin', '01712345678', 'Due', 'Product A', 5000, 2000, 3000, '', 'Initial'])
    ws.append(['2026-01-20', 'Rahim Uddin', '01712345678', 'Collection', '', '', '', '', 1000, 'Cash'])
    ws.append(['2026-01-22', 'Karim Mia', '01812345678', 'Due', 'Product B', 3000, 0, 3000, '', ''])
    ws.append(['2026-01-25', 'Karim Mia', '01812345678', 'Collection', '', '', '', '', 500, 'bKash'])

    # Phone column as text
    for row in ws.iter_rows(min_row=2, min_col=3, max_col=3):
        for cell in row:
            cell.number_format = '@'

    ws.column_dimensions['A'].width = 14
    ws.column_dimensions['B'].width = 25
    ws.column_dimensions['C'].width = 18
    ws.column_dimensions['D'].width = 14
    ws.column_dimensions['E'].width = 30
    ws.column_dimensions['F'].width = 14
    ws.column_dimensions['G'].width = 14
    ws.column_dimensions['H'].width = 14
    ws.column_dimensions['I'].width = 14
    ws.column_dimensions['J'].width = 30

    response = HttpResponse(
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )
    response['Content-Disposition'] = 'attachment; filename="unified_import_template.xlsx"'
    wb.save(response)
    return response