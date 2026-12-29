# due/views/due_import_views.py

import csv
import io
import json
import logging
from datetime import datetime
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
    """Normalize phone: strip spaces/dashes, keep leading 0, handle +880/880."""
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
    2. Name match (if single match)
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
# DUE IMPORT PAGE
# ============================================================
@login_required
def due_import(request):
    return render(request, 'due/due_import.html')


# ============================================================
# DUE IMPORT — PREVIEW
# ============================================================
@login_required
@require_POST
def due_import_preview(request):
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
    details_col = _find_col(header, ['details', 'description', 'বিবরণ'])
    total_col = _find_col(header, ['total amount', 'total', 'মোট'])
    paid_col = _find_col(header, ['paid amount', 'paid'])
    due_col = _find_col(header, ['due amount', 'due'])
    remarks_col = _find_col(header, ['remarks', 'note', 'মন্তব্য'])

    if name_col is None:
        return JsonResponse({'success': False, 'error': 'Header must contain a "Name" column.'})
    if total_col is None:
        return JsonResponse({'success': False, 'error': 'Header must contain a "Total Amount" column.'})
    if due_col is None:
        return JsonResponse({'success': False, 'error': 'Header must contain a "Due Amount" column.'})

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
            rdetails = str(row[details_col]).strip() if details_col is not None and details_col < len(row) and row[details_col] is not None else ''
            rtotal = _parse_decimal(row[total_col] if total_col < len(row) else None)
            rpaid = _parse_decimal(row[paid_col] if paid_col is not None and paid_col < len(row) else None)
            rdue = _parse_decimal(row[due_col] if due_col < len(row) else None)
            rremarks = str(row[remarks_col]).strip() if remarks_col is not None and remarks_col < len(row) and row[remarks_col] is not None else ''

            if not cname:
                invalid.append({'row': idx, 'name': '', 'reason': 'Name is empty'})
                continue
            if rtotal is None or rtotal <= 0:
                invalid.append({'row': idx, 'name': cname, 'reason': 'Total Amount must be > 0'})
                continue
            if rdue is None or rdue < 0:
                invalid.append({'row': idx, 'name': cname, 'reason': 'Due Amount must be >= 0'})
                continue

            customer, status, candidates = _resolve_customer(cname, cphone)

            if status == 'unmatched':
                unmatched.append({
                    'row': idx, 'name': cname, 'phone': cphone, 'details': rdetails,
                    'total': float(rtotal), 'paid': float(rpaid or 0),
                    'due': float(rdue), 'date': rdate.isoformat() if rdate else None,
                    'remarks': rremarks,
                    'reason': 'Customer not found',
                })
                continue

            if status == 'duplicate':
                duplicates.append({
                    'row': idx, 'name': cname, 'phone': cphone, 'details': rdetails,
                    'total': float(rtotal), 'paid': float(rpaid or 0),
                    'due': float(rdue), 'date': rdate.isoformat() if rdate else None,
                    'remarks': rremarks,
                    'candidates': [
                        {'id': c.id, 'customer_id': c.customer_id,
                         'name': c.name, 'phone': c.phone}
                        for c in candidates
                    ],
                    'reason': f'Multiple customers named "{cname}" in DB. Please pick one.',
                })
                continue

            paid_val = rpaid or Decimal('0')
            expected_due = rtotal - paid_val
            mismatch = abs(expected_due - rdue) > Decimal('0.01')

            will_add.append({
                'row': idx,
                'customer_id': customer.id,
                'customer_code': customer.customer_id,
                'customer_name': customer.name,
                'phone': cphone,
                'date': rdate.isoformat() if rdate else None,
                'details': rdetails,
                'total': float(rtotal),
                'paid': float(paid_val),
                'due': float(rdue),
                'remarks': rremarks,
                'mismatch': mismatch,
            })

        except Exception as e:
            invalid.append({'row': idx, 'name': cname if 'cname' in locals() else '', 'reason': f'Error: {e}'})

    tmp_name = default_storage.save(
        f'due_imports/{request.user.id}_{file.name}', file,
    )

    # Save preview result to storage for confirm step (no need to re-parse)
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
# DUE IMPORT — CONFIRM
# ============================================================
@login_required
@require_POST
def due_import_confirm(request):
    """
    Confirm — use preview data (saved JSON) to create records.
    This avoids re-parsing and re-resolving customers.
    """
    stored_file = request.POST.get('stored_file')
    preview_key = request.POST.get('preview_key')

    if not preview_key or not default_storage.exists(preview_key):
        return JsonResponse({'success': False, 'error': 'Preview data not found. Please preview again.'})

    try:
        with default_storage.open(preview_key, 'rb') as f:
            preview_data = json.loads(f.read().decode('utf-8'))
    except Exception as e:
        return JsonResponse({'success': False, 'error': f'Preview data read failed: {e}'})

    # Duplicate resolutions (from user's dropdown picks)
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

    try:
        with transaction.atomic():
            # ── Process will_add (already resolved customers) ──
            for r in will_add:
                try:
                    customer = Customer.objects.filter(pk=r['customer_id']).first()
                    if not customer:
                        skipped += 1
                        errors.append(f"Row {r['row']}: Customer #{r['customer_id']} not found.")
                        continue

                    rtotal = Decimal(str(r['total']))
                    rpaid = Decimal(str(r.get('paid', 0)))
                    rdate = None
                    if r.get('date'):
                        try:
                            rdate = datetime.strptime(r['date'], '%Y-%m-%d').date()
                        except ValueError:
                            rdate = None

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
                            paid_at=timezone.now(),
                            payment_method='cash',
                        )
                        added_payments += 1

                except Exception as e:
                    skipped += 1
                    errors.append(f"Row {r.get('row', '?')}: {e}")

            # ── Process duplicates (user picked customer) ──
            for r in duplicates:
                row_num = r['row']
                if row_num not in dup_map:
                    skipped += 1
                    continue  # user didn't pick — skip

                customer = Customer.objects.filter(pk=dup_map[row_num]).first()
                if not customer:
                    skipped += 1
                    errors.append(f"Row {row_num}: Selected customer not found.")
                    continue

                try:
                    rtotal = Decimal(str(r['total']))
                    rpaid = Decimal(str(r.get('paid', 0)))
                    rdate = None
                    if r.get('date'):
                        try:
                            rdate = datetime.strptime(r['date'], '%Y-%m-%d').date()
                        except ValueError:
                            rdate = None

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
                            paid_at=timezone.now(),
                            payment_method='cash',
                        )
                        added_payments += 1

                except Exception as e:
                    skipped += 1
                    errors.append(f"Row {row_num}: {e}")

    except Exception as e:
        logger.exception('due_import_confirm failed')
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
# DUE IMPORT — TEMPLATE
# ============================================================
@login_required
def due_import_template(request):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment

    wb = Workbook()
    ws = wb.active
    ws.title = 'Due_Import'

    headers = ['Date', 'Name', 'Phone', 'Details', 'Total Amount', 'Paid Amount', 'Due Amount', 'Remarks']
    ws.append(headers)
    for cell in ws[1]:
        cell.font = Font(bold=True, color='FFFFFF', size=11)
        cell.fill = PatternFill(start_color='F97316', end_color='F97316', fill_type='solid')
        cell.alignment = Alignment(horizontal='center')

    ws.append(['2026-01-15', 'Rahim Uddin', '01712345678', 'Product A', 5000, 2000, 3000, 'Initial'])
    ws.append(['2026-01-20', 'Karim Mia', '01812345678', 'Product B', 3000, 0, 3000, ''])

    # Phone column as text
    for row in ws.iter_rows(min_row=2, min_col=3, max_col=3):
        for cell in row:
            cell.number_format = '@'

    ws.column_dimensions['A'].width = 14
    ws.column_dimensions['B'].width = 25
    ws.column_dimensions['C'].width = 18
    ws.column_dimensions['D'].width = 30
    ws.column_dimensions['E'].width = 14
    ws.column_dimensions['F'].width = 14
    ws.column_dimensions['G'].width = 14
    ws.column_dimensions['H'].width = 30

    response = HttpResponse(
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )
    response['Content-Disposition'] = 'attachment; filename="due_import_template.xlsx"'
    wb.save(response)
    return response