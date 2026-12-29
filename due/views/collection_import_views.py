# due/views/collection_import_views.py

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
    """Convert date -> timezone-aware datetime (start of day)."""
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
    """Resolve customer: phone first, then name."""
    phone_norm = _normalize_phone(phone)

    if phone_norm:
        c = Customer.objects.filter(phone=phone_norm).first()
        if c:
            return c, 'ok', []

    if name:
        matches = list(Customer.objects.filter(name__iexact=name))
        if len(matches) == 1:
            return matches[0], 'ok', []
        if len(matches) > 1:
            return None, 'duplicate', matches

    return None, 'unmatched', []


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


# ============================================================
# COLLECTION IMPORT PAGE
# ============================================================
@login_required
def collection_import(request):
    return render(request, 'due/collection_import.html')


# ============================================================
# COLLECTION IMPORT — PREVIEW
# ============================================================
@login_required
@require_POST
def collection_import_preview(request):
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
    amount_col = _find_col(header, ['amount', 'টাকা'])
    remarks_col = _find_col(header, ['remarks', 'note', 'মন্তব্য'])

    if name_col is None:
        return JsonResponse({'success': False, 'error': 'Header must contain a "Customer Name" column.'})
    if amount_col is None:
        return JsonResponse({'success': False, 'error': 'Header must contain an "Amount" column.'})

    will_add = []
    duplicates = []
    unmatched = []
    invalid = []

    for idx, row in enumerate(rows[1:], start=2):
        try:
            cname = str(row[name_col]).strip() if name_col < len(row) and row[name_col] is not None else ''
            cphone_raw = row[phone_col] if phone_col is not None and phone_col < len(row) else None
            cphone = _normalize_phone(cphone_raw)
            rdate = _parse_date(row[date_col] if date_col is not None and date_col < len(row) else None)
            ramount = _parse_decimal(row[amount_col] if amount_col < len(row) else None)
            rremarks = str(row[remarks_col]).strip() if remarks_col is not None and remarks_col < len(row) and row[remarks_col] is not None else ''

            if not cname:
                invalid.append({'row': idx, 'name': '', 'reason': 'Customer name is empty'})
                continue
            if ramount is None or ramount <= 0:
                invalid.append({'row': idx, 'name': cname, 'reason': 'Amount must be > 0'})
                continue

            customer, status, candidates = _resolve_customer(cname, cphone)

            if status == 'unmatched':
                unmatched.append({
                    'row': idx, 'name': cname, 'phone': cphone, 'amount': float(ramount),
                    'date': rdate.isoformat() if rdate else None, 'remarks': rremarks,
                    'reason': 'Customer not found',
                })
                continue

            if status == 'duplicate':
                duplicates.append({
                    'row': idx, 'name': cname, 'phone': cphone, 'amount': float(ramount),
                    'date': rdate.isoformat() if rdate else None, 'remarks': rremarks,
                    'candidates': [
                        {'id': c.id, 'customer_id': c.customer_id,
                         'name': c.name, 'phone': c.phone}
                        for c in candidates
                    ],
                    'reason': f'Multiple customers named "{cname}" in DB. Please pick one.',
                })
                continue

            will_add.append({
                'row': idx,
                'customer_id': customer.id,
                'customer_code': customer.customer_id,
                'customer_name': customer.name,
                'phone': cphone,
                'date': rdate.isoformat() if rdate else None,
                'amount': float(ramount),
                'remarks': rremarks,
            })

        except Exception as e:
            invalid.append({'row': idx, 'name': cname if 'cname' in locals() else '', 'reason': f'Error: {e}'})

    tmp_name = default_storage.save(
        f'collection_imports/{request.user.id}_{file.name}', file,
    )

    # Save preview data (avoid re-parse/re-resolve on confirm)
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
    })


# ============================================================
# COLLECTION IMPORT — CONFIRM
# ============================================================
@login_required
@require_POST
def collection_import_confirm(request):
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

    added_payments = 0
    skipped = 0
    errors = []

    try:
        with transaction.atomic():
            # ── Will Add (already resolved) ──
            for r in will_add:
                try:
                    customer = Customer.objects.filter(pk=r['customer_id']).first()
                    if not customer:
                        skipped += 1
                        errors.append(f"Row {r['row']}: Customer not found")
                        continue

                    ramount = Decimal(str(r['amount']))
                    rdate = None
                    if r.get('date'):
                        try:
                            rdate = datetime.strptime(r['date'], '%Y-%m-%d').date()
                        except ValueError:
                            rdate = None

                    # ── date from Excel → paid_at ──
                    paid_at = _to_aware_datetime(rdate)

                    # Link to oldest due (optional)
                    due = customer.dues.order_by('created_at').first()

                    DuePayment.objects.create(
                        customer=customer,
                        due=due,
                        amount=ramount,
                        note=r.get('remarks') or 'Imported payment',
                        paid_at=paid_at,
                        payment_method='cash',
                    )
                    added_payments += 1

                except Exception as e:
                    skipped += 1
                    errors.append(f"Row {r.get('row', '?')}: {e}")

            # ── Duplicates (user picked customer) ──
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

                try:
                    ramount = Decimal(str(r['amount']))
                    rdate = None
                    if r.get('date'):
                        try:
                            rdate = datetime.strptime(r['date'], '%Y-%m-%d').date()
                        except ValueError:
                            rdate = None

                    paid_at = _to_aware_datetime(rdate)
                    due = customer.dues.order_by('created_at').first()

                    DuePayment.objects.create(
                        customer=customer,
                        due=due,
                        amount=ramount,
                        note=r.get('remarks') or 'Imported payment',
                        paid_at=paid_at,
                        payment_method='cash',
                    )
                    added_payments += 1

                except Exception as e:
                    skipped += 1
                    errors.append(f"Row {row_num}: {e}")

    except Exception as e:
        logger.exception('collection_import_confirm failed')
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
        'added_payments': added_payments,
        'skipped': skipped,
        'errors': errors[:30],
    })


# ============================================================
# COLLECTION IMPORT — TEMPLATE
# ============================================================
@login_required
def collection_import_template(request):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment

    wb = Workbook()
    ws = wb.active
    ws.title = 'Collection_Import'

    headers = ['Date', 'Customer Name', 'Phone', 'Amount', 'Remarks']
    ws.append(headers)
    for cell in ws[1]:
        cell.font = Font(bold=True, color='FFFFFF', size=11)
        cell.fill = PatternFill(start_color='10B981', end_color='10B981', fill_type='solid')
        cell.alignment = Alignment(horizontal='center')

    ws.append(['2026-01-20', 'Rahim Uddin', '01712345678', 1000, 'Cash'])
    ws.append(['2026-01-22', 'Karim Mia', '01812345678', 500, 'bKash'])

    # Phone column as text
    for row in ws.iter_rows(min_row=2, min_col=3, max_col=3):
        for cell in row:
            cell.number_format = '@'

    ws.column_dimensions['A'].width = 14
    ws.column_dimensions['B'].width = 25
    ws.column_dimensions['C'].width = 18
    ws.column_dimensions['D'].width = 14
    ws.column_dimensions['E'].width = 30

    response = HttpResponse(
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )
    response['Content-Disposition'] = 'attachment; filename="collection_import_template.xlsx"'
    wb.save(response)
    return response