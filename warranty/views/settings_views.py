import json
import csv
import io
import zipfile
from datetime import datetime

from django.shortcuts import render, redirect
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth import authenticate
from django.http import HttpResponse, JsonResponse
from django.core.management import call_command
from django.db import connection
from django.views.decorators.http import require_POST
from django.utils import timezone

from warranty.models import (
    Warranty, Supplier, Dispatch, DispatchItem, Courier, ShopSettings,
)
from warranty.forms import ShopSettingsForm
from warranty.views.activity_views import log_activity

from due.models import Customer, Due, DuePayment, DueItem
from operations.models import (
    ExpenseCategory, Expense, Staff, Attendance, SalaryPayment,
)


# ============================================================
# SETTINGS PAGE (Tabs)
# ============================================================
@login_required
def settings_page(request):
    if not request.user.is_superuser:
        messages.error(request, "You don't have permission to access settings.")
        return redirect('warranty:dashboard')

    shop = ShopSettings.load()

    if request.method == 'POST':
        form = ShopSettingsForm(request.POST, instance=shop)
        if form.is_valid():
            form.save()
            log_activity(request.user, 'settings_update', 'Updated shop settings', 'Settings', None)
            messages.success(request, "Settings updated successfully.")
            return redirect('warranty:settings')
    else:
        form = ShopSettingsForm(instance=shop)

    stats = {
        # Warranty app
        'warranties': Warranty.objects.count(),
        'suppliers': Supplier.objects.count(),
        'couriers': Courier.objects.count(),
        'dispatches': Dispatch.objects.count(),
        'dispatch_items': DispatchItem.objects.count(),
        # Due app
        'customers': Customer.objects.count(),
        'dues': Due.objects.count(),
        'due_items': DueItem.objects.count(),
        'payments': DuePayment.objects.count(),
        # Operations app
        'expense_categories': ExpenseCategory.objects.count(),
        'expenses': Expense.objects.count(),
        'staff': Staff.objects.count(),
        'attendances': Attendance.objects.count(),
        'salary_payments': SalaryPayment.objects.count(),
    }

    return render(request, 'warranty/settings.html', {
        'form': form,
        'shop': shop,
        'stats': stats,
    })


# ============================================================
# BACKUP — Export JSON (warranty + due + operations + settings)
# ============================================================
@login_required
def backup_export_json(request):
    if not request.user.is_superuser:
        messages.error(request, "Permission denied.")
        return redirect('warranty:dashboard')

    data = {
        'exported_at': timezone.now().isoformat(),
        'shop_settings': [],
        'suppliers': [],
        'couriers': [],
        'warranties': [],
        'dispatches': [],
        'dispatch_items': [],
        # Due app
        'due_customers': [],
        'dues': [],
        'due_items': [],
        'due_payments': [],
        # Operations app
        'expense_categories': [],
        'expenses': [],
        'staff': [],
        'attendances': [],
        'salary_payments': [],
    }

    # ── Shop settings ──
    for s in ShopSettings.objects.all():
        data['shop_settings'].append({
            'name': s.name, 'address': s.address, 'phone': s.phone,
            'email': s.email, 'footer_note': s.footer_note,
        })

    # ── Warranty app ──
    for s in Supplier.objects.all():
        data['suppliers'].append({
            'id': s.pk, 'name': s.name, 'contact_person': s.contact_person,
            'phone': s.phone, 'email': s.email, 'address': s.address,
            'is_active': s.is_active,
        })

    for c in Courier.objects.all():
        data['couriers'].append({
            'id': c.pk, 'name': c.name, 'phone': c.phone, 'email': c.email,
            'address': c.address, 'tracking_url': c.tracking_url,
            'is_active': c.is_active,
        })

    for w in Warranty.objects.all():
        data['warranties'].append({
            'id': w.pk, 'invoice_number': w.invoice_number,
            'product_name': w.product_name, 'brand': w.brand,
            'model_number': w.model_number, 'serial_number': w.serial_number,
            'problem_description': w.problem_description, 'quantity': w.quantity,
            'supplier_id': w.supplier_id, 'customer_name': w.customer_name,
            'customer_phone': w.customer_phone, 'customer_address': w.customer_address,
            'purchase_date': w.purchase_date.isoformat() if w.purchase_date else None,
            'duration_value': w.duration_value, 'duration_unit': w.duration_unit,
            'expiry_date': w.expiry_date.isoformat() if w.expiry_date else None,
            'status': w.status, 'note': w.note,
            'delivered_to_customer': w.delivered_to_customer,
            'delivery_date': w.delivery_date.isoformat() if w.delivery_date else None,
            'delivery_charge': float(w.delivery_charge or 0),
        })

    for d in Dispatch.objects.all():
        data['dispatches'].append({
            'id': d.pk, 'supplier_id': d.supplier_id,
            'courier_name': d.courier_name, 'tracking_number': d.tracking_number,
            'dispatch_date': d.dispatch_date.isoformat() if d.dispatch_date else None,
            'status': d.status, 'notes': d.notes,
        })

    for di in DispatchItem.objects.all():
        data['dispatch_items'].append({
            'id': di.pk, 'dispatch_id': di.dispatch_id,
            'warranty_id': di.warranty_id,
            'old_serial_number': di.old_serial_number,
            'new_serial_number': di.new_serial_number,
            'is_replaced': di.is_replaced, 'note': di.note, 'status': di.status,
        })

    # ── Due app ──
    for c in Customer.objects.all():
        data['due_customers'].append({
            'id': c.pk,
            'customer_id': c.customer_id,
            'name': c.name,
            'phone': c.phone,
            'address': c.address or '',
            'created_at': c.created_at.isoformat() if c.created_at else None,
        })

    for d in Due.objects.all():
        data['dues'].append({
            'id': d.pk,
            'customer_id': d.customer_id,
            'amount': float(d.amount),
            'invoice_ref': d.invoice_ref or '',
            'description': d.description or '',
            'due_date': d.due_date.isoformat() if d.due_date else None,
            'expected_date': d.expected_date.isoformat() if d.expected_date else None,
            'remarks': d.remarks or '',
            'created_at': d.created_at.isoformat() if d.created_at else None,
        })

    for it in DueItem.objects.all():
        data['due_items'].append({
            'id': it.pk,
            'due_id': it.due_id,
            'product_name': it.product_name,
            'qty': float(it.qty),
            'price': float(it.price),
            'total': float(it.total),
        })

    for p in DuePayment.objects.all():
        data['due_payments'].append({
            'id': p.pk,
            'customer_id': p.customer_id,
            'due_id': p.due_id,
            'amount': float(p.amount),
            'payment_method': p.payment_method,
            'note': p.note or '',
            'paid_at': p.paid_at.isoformat() if p.paid_at else None,
        })

    # ── Operations app ──
    for ec in ExpenseCategory.objects.all():
        data['expense_categories'].append({
            'id': ec.pk, 'name': ec.name,
            'description': ec.description or '',
        })

    for e in Expense.objects.all():
        data['expenses'].append({
            'id': e.pk, 'expense_id': e.expense_id,
            'category_id': e.category_id,
            'title': e.title,
            'amount': float(e.amount),
            'payment_method': e.payment_method,
            'expense_date': e.expense_date.isoformat() if e.expense_date else None,
            'note': e.note or '',
            'reference': e.reference or '',
            'created_by_id': e.created_by_id,
            'created_at': e.created_at.isoformat() if e.created_at else None,
        })

    for s in Staff.objects.all():
        data['staff'].append({
            'id': s.pk, 'name': s.name,
            'phone': s.phone or '',
            'designation': s.designation or '',
            'salary': float(s.salary),
            'is_active': s.is_active,
            'created_at': s.created_at.isoformat() if s.created_at else None,
        })

    for a in Attendance.objects.all():
        data['attendances'].append({
            'id': a.pk, 'staff_id': a.staff_id,
            'date': a.date.isoformat() if a.date else None,
            'status': a.status,
            'note': a.note or '',
        })

    for sp in SalaryPayment.objects.all():
        data['salary_payments'].append({
            'id': sp.pk, 'staff_id': sp.staff_id,
            'amount': float(sp.amount),
            'month': sp.month, 'year': sp.year,
            'note': sp.note or '',
            'paid_at': sp.paid_at.isoformat() if sp.paid_at else None,
        })

    response = HttpResponse(
        json.dumps(data, indent=2, ensure_ascii=False),
        content_type='application/json'
    )
    response['Content-Disposition'] = (
        f'attachment; filename="backup_{timezone.now().strftime("%Y%m%d_%H%M%S")}.json"'
    )
    return response


# ============================================================
# BACKUP — Export CSV (ZIP) — warranty + due + operations
# ============================================================
@login_required
def backup_export_csv(request):
    if not request.user.is_superuser:
        messages.error(request, "Permission denied.")
        return redirect('warranty:dashboard')

    buffer = io.BytesIO()
    zf = zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED)

    def write_csv(filename, headers, rows):
        sio = io.StringIO()
        writer = csv.writer(sio)
        writer.writerow(headers)
        for row in rows:
            writer.writerow(row)
        zf.writestr(filename, sio.getvalue())

    # ── Warranty app ──
    write_csv(
        'suppliers.csv',
        ['id', 'name', 'contact_person', 'phone', 'email', 'address', 'is_active'],
        [[s.pk, s.name, s.contact_person, s.phone, s.email, s.address, s.is_active]
         for s in Supplier.objects.all()]
    )

    write_csv(
        'couriers.csv',
        ['id', 'name', 'phone', 'email', 'address', 'tracking_url', 'is_active'],
        [[c.pk, c.name, c.phone, c.email, c.address, c.tracking_url, c.is_active]
         for c in Courier.objects.all()]
    )

    write_csv(
        'warranties.csv',
        ['id', 'invoice_number', 'product_name', 'serial_number',
         'customer_name', 'customer_phone', 'supplier_id', 'status',
         'expiry_date', 'delivery_charge', 'delivered_to_customer'],
        [[w.pk, w.invoice_number, w.product_name, w.serial_number,
          w.customer_name, w.customer_phone, w.supplier_id or '', w.status,
          w.expiry_date.isoformat() if w.expiry_date else '',
          float(w.delivery_charge or 0), w.delivered_to_customer]
         for w in Warranty.objects.all()]
    )

    write_csv(
        'dispatches.csv',
        ['id', 'courier_name', 'tracking_number', 'dispatch_date', 'status', 'supplier_id'],
        [[d.pk, d.courier_name, d.tracking_number,
          d.dispatch_date.isoformat() if d.dispatch_date else '',
          d.status, d.supplier_id or '']
         for d in Dispatch.objects.all()]
    )

    write_csv(
        'dispatch_items.csv',
        ['id', 'dispatch_id', 'warranty_id', 'old_serial_number',
         'new_serial_number', 'is_replaced', 'status'],
        [[di.pk, di.dispatch_id, di.warranty_id, di.old_serial_number,
          di.new_serial_number, di.is_replaced, di.status]
         for di in DispatchItem.objects.all()]
    )

    # ── Due app ──
    write_csv(
        'due_customers.csv',
        ['id', 'customer_id', 'name', 'phone', 'address', 'created_at'],
        [[c.pk, c.customer_id, c.name, c.phone, c.address or '',
          c.created_at.isoformat() if c.created_at else '']
         for c in Customer.objects.all()]
    )

    write_csv(
        'dues.csv',
        ['id', 'customer_id', 'amount', 'invoice_ref', 'description',
         'due_date', 'expected_date', 'remarks', 'created_at'],
        [[d.pk, d.customer_id, float(d.amount), d.invoice_ref or '',
          d.description or '',
          d.due_date.isoformat() if d.due_date else '',
          d.expected_date.isoformat() if d.expected_date else '',
          d.remarks or '',
          d.created_at.isoformat() if d.created_at else '']
         for d in Due.objects.all()]
    )

    write_csv(
        'due_items.csv',
        ['id', 'due_id', 'product_name', 'qty', 'price', 'total'],
        [[it.pk, it.due_id, it.product_name,
          float(it.qty), float(it.price), float(it.total)]
         for it in DueItem.objects.all()]
    )

    write_csv(
        'due_payments.csv',
        ['id', 'customer_id', 'due_id', 'amount', 'payment_method', 'note', 'paid_at'],
        [[p.pk, p.customer_id, p.due_id or '', float(p.amount),
          p.payment_method, p.note or '',
          p.paid_at.isoformat() if p.paid_at else '']
         for p in DuePayment.objects.all()]
    )

    # ── Operations app ──
    write_csv(
        'expense_categories.csv',
        ['id', 'name', 'description'],
        [[ec.pk, ec.name, ec.description or '']
         for ec in ExpenseCategory.objects.all()]
    )

    write_csv(
        'expenses.csv',
        ['id', 'expense_id', 'category_id', 'title', 'amount',
         'payment_method', 'expense_date', 'note', 'reference', 'created_by_id'],
        [[e.pk, e.expense_id, e.category_id, e.title, float(e.amount),
          e.payment_method,
          e.expense_date.isoformat() if e.expense_date else '',
          e.note or '', e.reference or '', e.created_by_id or '']
         for e in Expense.objects.all()]
    )

    write_csv(
        'staff.csv',
        ['id', 'name', 'phone', 'designation', 'salary', 'is_active'],
        [[s.pk, s.name, s.phone or '', s.designation or '',
          float(s.salary), s.is_active]
         for s in Staff.objects.all()]
    )

    write_csv(
        'attendances.csv',
        ['id', 'staff_id', 'date', 'status', 'note'],
        [[a.pk, a.staff_id,
          a.date.isoformat() if a.date else '',
          a.status, a.note or '']
         for a in Attendance.objects.all()]
    )

    write_csv(
        'salary_payments.csv',
        ['id', 'staff_id', 'amount', 'month', 'year', 'note', 'paid_at'],
        [[sp.pk, sp.staff_id, float(sp.amount), sp.month, sp.year,
          sp.note or '',
          sp.paid_at.isoformat() if sp.paid_at else '']
         for sp in SalaryPayment.objects.all()]
    )

    zf.close()

    response = HttpResponse(buffer.getvalue(), content_type='application/zip')
    response['Content-Disposition'] = (
        f'attachment; filename="backup_csv_{timezone.now().strftime("%Y%m%d_%H%M%S")}.zip"'
    )
    return response


# ============================================================
# DATABASE — Clear all data (admin only) — warranty + due + operations
# ============================================================
@login_required
@require_POST
def database_clear(request):
    if not request.user.is_superuser:
        return JsonResponse({'success': False, 'error': 'Permission denied.'}, status=403)

    password = request.POST.get('password', '').strip()
    if not password:
        return JsonResponse({
            'success': False,
            'error': 'Password is required to confirm this action.'
        }, status=400)

    user = authenticate(username=request.user.username, password=password)
    if user is None:
        return JsonResponse({
            'success': False,
            'error': 'Incorrect password. Action cancelled.'
        }, status=400)

    try:
        # ── Warranty app (order matters for FK) ──
        DispatchItem.objects.all().delete()
        Dispatch.objects.all().delete()
        Warranty.objects.all().delete()
        Supplier.objects.all().delete()
        Courier.objects.all().delete()

        # ── Due app (order matters for FK) ──
        DueItem.objects.all().delete()
        DuePayment.objects.all().delete()
        Due.objects.all().delete()
        Customer.objects.all().delete()

        # ── Operations app (order matters for FK) ──
        SalaryPayment.objects.all().delete()
        Attendance.objects.all().delete()
        Staff.objects.all().delete()
        Expense.objects.all().delete()
        ExpenseCategory.objects.all().delete()

        tables = [
            # warranty
            'warranty_dispatchitem', 'warranty_dispatch', 'warranty_warranty',
            'warranty_supplier', 'warranty_courier',
            # due
            'due_dueitem', 'due_duepayment', 'due_due', 'due_customer',
            # operations
            'operations_salarypayment', 'operations_attendance',
            'operations_expense', 'operations_expensecategory', 'operations_staff',
        ]

        with connection.cursor() as cursor:
            db_engine = connection.vendor

            if db_engine == 'sqlite':
                for table in tables:
                    try:
                        cursor.execute("DELETE FROM sqlite_sequence WHERE name = %s", [table])
                    except Exception:
                        pass
            elif db_engine == 'postgresql':
                for table in tables:
                    try:
                        cursor.execute(f"ALTER SEQUENCE {table}_id_seq RESTART WITH 1")
                    except Exception:
                        pass
            elif db_engine == 'mysql':
                for table in tables:
                    try:
                        cursor.execute(f"ALTER TABLE {table} AUTO_INCREMENT = 1")
                    except Exception:
                        pass

        log_activity(request.user, 'database_clear', 'Cleared all data + reset ID sequences', 'Database', None)
        return JsonResponse({
            'success': True,
            'message': 'All data cleared (warranty + due + operations). IDs will start from 1.',
        })
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)}, status=400)


# ============================================================
# DATABASE — Run migrations
# ============================================================
@login_required
@require_POST
def database_migrate(request):
    if not request.user.is_superuser:
        return JsonResponse({'success': False, 'error': 'Permission denied.'}, status=403)

    try:
        call_command('migrate', verbosity=0)
        return JsonResponse({'success': True, 'message': 'Migrations applied successfully.'})
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)}, status=400)


# ============================================================
# BACKUP IMPORT — JSON (warranty + due + operations + settings)
# ============================================================
@login_required
@require_POST
def backup_import_json(request):
    if not request.user.is_superuser:
        return JsonResponse({'success': False, 'error': 'Permission denied.'}, status=403)

    if 'file' not in request.FILES:
        return JsonResponse({'success': False, 'error': 'No file uploaded.'}, status=400)

    file = request.FILES['file']

    if not file.name.endswith('.json'):
        return JsonResponse({'success': False, 'error': 'File must be .json'}, status=400)

    try:
        data = json.loads(file.read().decode('utf-8'))
    except Exception as e:
        return JsonResponse({'success': False, 'error': f'Invalid JSON: {e}'}, status=400)

    counts = {
        'suppliers': 0, 'couriers': 0, 'warranties': 0,
        'dispatches': 0, 'dispatch_items': 0,
        'due_customers': 0, 'dues': 0, 'due_items': 0, 'due_payments': 0,
        'expense_categories': 0, 'expenses': 0, 'staff': 0,
        'attendances': 0, 'salary_payments': 0,
    }

    try:
        # ── Shop settings ──
        if data.get('shop_settings'):
            s = ShopSettings.load()
            ss = data['shop_settings'][0]
            s.name = ss.get('name', s.name)
            s.address = ss.get('address', s.address)
            s.phone = ss.get('phone', s.phone)
            s.email = ss.get('email', s.email)
            s.footer_note = ss.get('footer_note', s.footer_note)
            s.save()

        # ── Warranty app: suppliers, couriers first ──
        for sup in data.get('suppliers', []):
            Supplier.objects.update_or_create(
                pk=sup.get('id'),
                defaults={
                    'name': sup.get('name', ''),
                    'contact_person': sup.get('contact_person', ''),
                    'phone': sup.get('phone', ''),
                    'email': sup.get('email', ''),
                    'address': sup.get('address', ''),
                    'is_active': sup.get('is_active', True),
                }
            )
            counts['suppliers'] += 1

        for c in data.get('couriers', []):
            Courier.objects.update_or_create(
                pk=c.get('id'),
                defaults={
                    'name': c.get('name', ''),
                    'phone': c.get('phone', ''),
                    'email': c.get('email', ''),
                    'address': c.get('address', ''),
                    'tracking_url': c.get('tracking_url', ''),
                    'is_active': c.get('is_active', True),
                }
            )
            counts['couriers'] += 1

        for w in data.get('warranties', []):
            purchase_date_obj = timezone.now().date()
            if w.get('purchase_date'):
                try:
                    purchase_date_obj = datetime.strptime(w['purchase_date'], '%Y-%m-%d').date()
                except (ValueError, TypeError):
                    pass

            expiry_date_obj = None
            if w.get('expiry_date'):
                try:
                    expiry_date_obj = datetime.strptime(w['expiry_date'], '%Y-%m-%d').date()
                except (ValueError, TypeError):
                    pass

            delivery_date_obj = None
            if w.get('delivery_date'):
                try:
                    delivery_date_obj = datetime.strptime(w['delivery_date'], '%Y-%m-%d').date()
                except (ValueError, TypeError):
                    pass

            Warranty.objects.update_or_create(
                pk=w.get('id'),
                defaults={
                    'invoice_number': w.get('invoice_number', ''),
                    'product_name': w.get('product_name', ''),
                    'brand': w.get('brand', ''),
                    'model_number': w.get('model_number', ''),
                    'serial_number': w.get('serial_number', ''),
                    'problem_description': w.get('problem_description', ''),
                    'quantity': w.get('quantity', 1),
                    'supplier_id': w.get('supplier_id'),
                    'customer_name': w.get('customer_name', ''),
                    'customer_phone': w.get('customer_phone', ''),
                    'customer_address': w.get('customer_address', ''),
                    'purchase_date': purchase_date_obj,
                    'duration_value': w.get('duration_value', 330),
                    'duration_unit': w.get('duration_unit', 'days'),
                    'status': w.get('status', 'pending'),
                    'note': w.get('note', ''),
                    'delivered_to_customer': w.get('delivered_to_customer', False),
                    'delivery_date': delivery_date_obj,
                    'delivery_charge': w.get('delivery_charge', 0),
                }
            )
            counts['warranties'] += 1

        for d in data.get('dispatches', []):
            dispatch_date_obj = timezone.now().date()
            if d.get('dispatch_date'):
                try:
                    dispatch_date_obj = datetime.strptime(d['dispatch_date'], '%Y-%m-%d').date()
                except (ValueError, TypeError):
                    pass

            Dispatch.objects.update_or_create(
                pk=d.get('id'),
                defaults={
                    'supplier_id': d.get('supplier_id'),
                    'courier_name': d.get('courier_name', ''),
                    'tracking_number': d.get('tracking_number', ''),
                    'dispatch_date': dispatch_date_obj,
                    'status': d.get('status', 'pending'),
                    'notes': d.get('notes', ''),
                    'created_by': request.user,
                }
            )
            counts['dispatches'] += 1

        for di in data.get('dispatch_items', []):
            DispatchItem.objects.update_or_create(
                pk=di.get('id'),
                defaults={
                    'dispatch_id': di.get('dispatch_id'),
                    'warranty_id': di.get('warranty_id'),
                    'old_serial_number': di.get('old_serial_number', ''),
                    'new_serial_number': di.get('new_serial_number', ''),
                    'is_replaced': di.get('is_replaced', False),
                    'note': di.get('note', ''),
                    'status': di.get('status', 'pending'),
                }
            )
            counts['dispatch_items'] += 1

        # ── Due app: customers first ──
        for c in data.get('due_customers', []):
            Customer.objects.update_or_create(
                pk=c.get('id'),
                defaults={
                    'customer_id': c.get('customer_id', ''),
                    'name': c.get('name', ''),
                    'phone': c.get('phone', ''),
                    'address': c.get('address', '') or None,
                }
            )
            counts['due_customers'] += 1

        # ── Dues ──
        for d in data.get('dues', []):
            due_date_obj = None
            if d.get('due_date'):
                try:
                    due_date_obj = datetime.strptime(d['due_date'], '%Y-%m-%d').date()
                except (ValueError, TypeError):
                    pass

            expected_date_obj = None
            if d.get('expected_date'):
                try:
                    expected_date_obj = datetime.strptime(d['expected_date'], '%Y-%m-%d').date()
                except (ValueError, TypeError):
                    pass

            Due.objects.update_or_create(
                pk=d.get('id'),
                defaults={
                    'customer_id': d.get('customer_id'),
                    'amount': d.get('amount', 0),
                    'invoice_ref': d.get('invoice_ref') or None,
                    'description': d.get('description') or None,
                    'due_date': due_date_obj,
                    'expected_date': expected_date_obj,
                    'remarks': d.get('remarks') or None,
                }
            )
            counts['dues'] += 1

        # ── Due items ──
        for it in data.get('due_items', []):
            DueItem.objects.update_or_create(
                pk=it.get('id'),
                defaults={
                    'due_id': it.get('due_id'),
                    'product_name': it.get('product_name', ''),
                    'qty': it.get('qty', 1),
                    'price': it.get('price', 0),
                    'total': it.get('total', 0),
                }
            )
            counts['due_items'] += 1

        # ── Due payments ──
        for p in data.get('due_payments', []):
            paid_at_obj = timezone.now()
            if p.get('paid_at'):
                try:
                    raw = p['paid_at']
                    if 'T' in raw:
                        paid_at_obj = datetime.fromisoformat(raw)
                    else:
                        paid_at_obj = datetime.strptime(raw, '%Y-%m-%d')
                        paid_at_obj = timezone.make_aware(paid_at_obj)
                except (ValueError, TypeError):
                    pass

            DuePayment.objects.update_or_create(
                pk=p.get('id'),
                defaults={
                    'customer_id': p.get('customer_id'),
                    'due_id': p.get('due_id') or None,
                    'amount': p.get('amount', 0),
                    'payment_method': p.get('payment_method', 'cash'),
                    'note': p.get('note') or None,
                    'paid_at': paid_at_obj,
                }
            )
            counts['due_payments'] += 1

        # ── Operations app: expense categories first ──
        for ec in data.get('expense_categories', []):
            ExpenseCategory.objects.update_or_create(
                pk=ec.get('id'),
                defaults={
                    'name': ec.get('name', ''),
                    'description': ec.get('description') or None,
                }
            )
            counts['expense_categories'] += 1

        # ── Staff ──
        for s in data.get('staff', []):
            Staff.objects.update_or_create(
                pk=s.get('id'),
                defaults={
                    'name': s.get('name', ''),
                    'phone': s.get('phone') or None,
                    'designation': s.get('designation') or None,
                    'salary': s.get('salary', 0),
                    'is_active': s.get('is_active', True),
                }
            )
            counts['staff'] += 1

        # ── Expenses ──
        for e in data.get('expenses', []):
            expense_date_obj = timezone.now().date()
            if e.get('expense_date'):
                try:
                    expense_date_obj = datetime.strptime(e['expense_date'], '%Y-%m-%d').date()
                except (ValueError, TypeError):
                    pass

            Expense.objects.update_or_create(
                pk=e.get('id'),
                defaults={
                    'expense_id': e.get('expense_id', ''),
                    'category_id': e.get('category_id'),
                    'title': e.get('title', ''),
                    'amount': e.get('amount', 0),
                    'payment_method': e.get('payment_method', 'cash'),
                    'expense_date': expense_date_obj,
                    'note': e.get('note') or None,
                    'reference': e.get('reference') or None,
                    'created_by_id': e.get('created_by_id') or None,
                }
            )
            counts['expenses'] += 1

        # ── Attendance ──
        for a in data.get('attendances', []):
            att_date_obj = timezone.now().date()
            if a.get('date'):
                try:
                    att_date_obj = datetime.strptime(a['date'], '%Y-%m-%d').date()
                except (ValueError, TypeError):
                    pass

            Attendance.objects.update_or_create(
                pk=a.get('id'),
                defaults={
                    'staff_id': a.get('staff_id'),
                    'date': att_date_obj,
                    'status': a.get('status', 'present'),
                    'note': a.get('note') or None,
                }
            )
            counts['attendances'] += 1

        # ── Salary payments ──
        for sp in data.get('salary_payments', []):
            paid_at_obj = timezone.now()
            if sp.get('paid_at'):
                try:
                    raw = sp['paid_at']
                    if 'T' in raw:
                        paid_at_obj = datetime.fromisoformat(raw)
                    else:
                        paid_at_obj = datetime.strptime(raw, '%Y-%m-%d')
                        paid_at_obj = timezone.make_aware(paid_at_obj)
                except (ValueError, TypeError):
                    pass

            SalaryPayment.objects.update_or_create(
                pk=sp.get('id'),
                defaults={
                    'staff_id': sp.get('staff_id'),
                    'amount': sp.get('amount', 0),
                    'month': sp.get('month', 1),
                    'year': sp.get('year', timezone.now().year),
                    'note': sp.get('note') or None,
                    'paid_at': paid_at_obj,
                }
            )
            counts['salary_payments'] += 1

        # ══════════════════════════════════════════════════════════
        # Post-import: PostgreSQL sequences MUST be synced after any
        # bulk data load with explicit IDs. Without this, the next
        # INSERT collides with an existing primary key.
        # ══════════════════════════════════════════════════════════
        from due.views.due_views import sync_all_sequences
        sync_all_sequences()

        log_activity(request.user, 'backup_import', f'Imported JSON backup: {counts}', 'Database', None)

        return JsonResponse({
            'success': True,
            'message': (
                f"Backup imported — "
                f"Warranty: {counts['suppliers']} suppliers, {counts['couriers']} couriers, "
                f"{counts['warranties']} warranties, {counts['dispatches']} dispatches, "
                f"{counts['dispatch_items']} items · "
                f"Due: {counts['due_customers']} customers, {counts['dues']} dues, "
                f"{counts['due_items']} items, {counts['due_payments']} payments · "
                f"Operations: {counts['expense_categories']} categories, {counts['staff']} staff, "
                f"{counts['expenses']} expenses, {counts['attendances']} attendances, "
                f"{counts['salary_payments']} salary payments."
            ),
            'counts': counts,
        })
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)}, status=400)


    
# ============================================================
# BACKUP IMPORT — CSV (ZIP) — warranty + due + operations
# ============================================================
@login_required
@require_POST
def backup_import_csv(request):
    if not request.user.is_superuser:
        return JsonResponse({'success': False, 'error': 'Permission denied.'}, status=403)

    if 'file' not in request.FILES:
        return JsonResponse({'success': False, 'error': 'No file uploaded.'}, status=400)

    file = request.FILES['file']

    if not file.name.endswith('.zip'):
        return JsonResponse({'success': False, 'error': 'File must be .zip'}, status=400)

    counts = {
        'suppliers': 0, 'couriers': 0, 'warranties': 0,
        'dispatches': 0, 'dispatch_items': 0,
        'due_customers': 0, 'dues': 0, 'due_items': 0, 'due_payments': 0,
        'expense_categories': 0, 'expenses': 0, 'staff': 0,
        'attendances': 0, 'salary_payments': 0,
    }

    def to_bool(val, default=False):
        if isinstance(val, bool):
            return val
        if val is None:
            return default
        return str(val).strip().lower() in ('true', '1', 'yes', 'y')

    try:
        with zipfile.ZipFile(file, 'r') as zf:
            names = zf.namelist()

            # ── Warranty: suppliers ──
            if 'suppliers.csv' in names:
                content = zf.read('suppliers.csv').decode('utf-8')
                reader = csv.DictReader(io.StringIO(content))
                for row in reader:
                    Supplier.objects.update_or_create(
                        pk=int(row['id']),
                        defaults={
                            'name': row.get('name', ''),
                            'contact_person': row.get('contact_person', ''),
                            'phone': row.get('phone', ''),
                            'email': row.get('email', ''),
                            'address': row.get('address', ''),
                            'is_active': to_bool(row.get('is_active'), True),
                        }
                    )
                    counts['suppliers'] += 1

            # ── Warranty: couriers ──
            if 'couriers.csv' in names:
                content = zf.read('couriers.csv').decode('utf-8')
                reader = csv.DictReader(io.StringIO(content))
                for row in reader:
                    Courier.objects.update_or_create(
                        pk=int(row['id']),
                        defaults={
                            'name': row.get('name', ''),
                            'phone': row.get('phone', ''),
                            'email': row.get('email', ''),
                            'address': row.get('address', ''),
                            'tracking_url': row.get('tracking_url', ''),
                            'is_active': to_bool(row.get('is_active'), True),
                        }
                    )
                    counts['couriers'] += 1

            # ── Warranty: warranties ──
            if 'warranties.csv' in names:
                content = zf.read('warranties.csv').decode('utf-8')
                reader = csv.DictReader(io.StringIO(content))
                for row in reader:
                    purchase_date_obj = timezone.now().date()
                    if row.get('purchase_date'):
                        try:
                            purchase_date_obj = datetime.strptime(row['purchase_date'], '%Y-%m-%d').date()
                        except (ValueError, TypeError):
                            pass

                    expiry_date_obj = None
                    if row.get('expiry_date'):
                        try:
                            expiry_date_obj = datetime.strptime(row['expiry_date'], '%Y-%m-%d').date()
                        except (ValueError, TypeError):
                            pass

                    delivery_date_obj = None
                    if row.get('delivery_date'):
                        try:
                            delivery_date_obj = datetime.strptime(row['delivery_date'], '%Y-%m-%d').date()
                        except (ValueError, TypeError):
                            pass

                    Warranty.objects.update_or_create(
                        pk=int(row['id']),
                        defaults={
                            'invoice_number': row.get('invoice_number', ''),
                            'product_name': row.get('product_name', ''),
                            'serial_number': row.get('serial_number', ''),
                            'customer_name': row.get('customer_name', ''),
                            'customer_phone': row.get('customer_phone', ''),
                            'supplier_id': int(row['supplier_id']) if row.get('supplier_id') else None,
                            'status': row.get('status', 'pending'),
                            'purchase_date': purchase_date_obj,
                            'expiry_date': expiry_date_obj,
                            'delivery_date': delivery_date_obj,
                            'delivery_charge': float(row.get('delivery_charge') or 0),
                            'delivered_to_customer': to_bool(row.get('delivered_to_customer'), False),
                        }
                    )
                    counts['warranties'] += 1

            # ── Warranty: dispatches ──
            if 'dispatches.csv' in names:
                content = zf.read('dispatches.csv').decode('utf-8')
                reader = csv.DictReader(io.StringIO(content))
                for row in reader:
                    dispatch_date_obj = timezone.now().date()
                    if row.get('dispatch_date'):
                        try:
                            dispatch_date_obj = datetime.strptime(row['dispatch_date'], '%Y-%m-%d').date()
                        except (ValueError, TypeError):
                            pass

                    Dispatch.objects.update_or_create(
                        pk=int(row['id']),
                        defaults={
                            'courier_name': row.get('courier_name', ''),
                            'tracking_number': row.get('tracking_number', ''),
                            'dispatch_date': dispatch_date_obj,
                            'status': row.get('status', 'pending'),
                            'supplier_id': int(row['supplier_id']) if row.get('supplier_id') else None,
                            'created_by': request.user,
                        }
                    )
                    counts['dispatches'] += 1

            # ── Warranty: dispatch items ──
            if 'dispatch_items.csv' in names:
                content = zf.read('dispatch_items.csv').decode('utf-8')
                reader = csv.DictReader(io.StringIO(content))
                for row in reader:
                    DispatchItem.objects.update_or_create(
                        pk=int(row['id']),
                        defaults={
                            'dispatch_id': int(row['dispatch_id']),
                            'warranty_id': int(row['warranty_id']),
                            'old_serial_number': row.get('old_serial_number', ''),
                            'new_serial_number': row.get('new_serial_number', ''),
                            'is_replaced': to_bool(row.get('is_replaced'), False),
                            'status': row.get('status', 'pending'),
                        }
                    )
                    counts['dispatch_items'] += 1

            # ═══════════════════════════════════════════
            # DUE APP
            # ═══════════════════════════════════════════

            # ── Due: customers ──
            if 'due_customers.csv' in names:
                content = zf.read('due_customers.csv').decode('utf-8')
                reader = csv.DictReader(io.StringIO(content))
                for row in reader:
                    Customer.objects.update_or_create(
                        pk=int(row['id']),
                        defaults={
                            'customer_id': row.get('customer_id', ''),
                            'name': row.get('name', ''),
                            'phone': row.get('phone', ''),
                            'address': row.get('address', '') or None,
                        }
                    )
                    counts['due_customers'] += 1

            # ── Due: dues ──
            if 'dues.csv' in names:
                content = zf.read('dues.csv').decode('utf-8')
                reader = csv.DictReader(io.StringIO(content))
                for row in reader:
                    due_date_obj = None
                    if row.get('due_date'):
                        try:
                            due_date_obj = datetime.strptime(row['due_date'], '%Y-%m-%d').date()
                        except (ValueError, TypeError):
                            pass

                    expected_date_obj = None
                    if row.get('expected_date'):
                        try:
                            expected_date_obj = datetime.strptime(row['expected_date'], '%Y-%m-%d').date()
                        except (ValueError, TypeError):
                            pass

                    Due.objects.update_or_create(
                        pk=int(row['id']),
                        defaults={
                            'customer_id': int(row['customer_id']),
                            'amount': float(row.get('amount') or 0),
                            'invoice_ref': row.get('invoice_ref') or None,
                            'description': row.get('description') or None,
                            'due_date': due_date_obj,
                            'expected_date': expected_date_obj,
                            'remarks': row.get('remarks') or None,
                        }
                    )
                    counts['dues'] += 1

            # ── Due: items ──
            if 'due_items.csv' in names:
                content = zf.read('due_items.csv').decode('utf-8')
                reader = csv.DictReader(io.StringIO(content))
                for row in reader:
                    DueItem.objects.update_or_create(
                        pk=int(row['id']),
                        defaults={
                            'due_id': int(row['due_id']),
                            'product_name': row.get('product_name', ''),
                            'qty': float(row.get('qty') or 1),
                            'price': float(row.get('price') or 0),
                            'total': float(row.get('total') or 0),
                        }
                    )
                    counts['due_items'] += 1

            # ── Due: payments ──
            if 'due_payments.csv' in names:
                content = zf.read('due_payments.csv').decode('utf-8')
                reader = csv.DictReader(io.StringIO(content))
                for row in reader:
                    paid_at_obj = timezone.now()
                    if row.get('paid_at'):
                        try:
                            raw = row['paid_at']
                            if 'T' in raw:
                                paid_at_obj = datetime.fromisoformat(raw)
                            else:
                                paid_at_obj = datetime.strptime(raw, '%Y-%m-%d')
                                paid_at_obj = timezone.make_aware(paid_at_obj)
                        except (ValueError, TypeError):
                            pass

                    DuePayment.objects.update_or_create(
                        pk=int(row['id']),
                        defaults={
                            'customer_id': int(row['customer_id']),
                            'due_id': int(row['due_id']) if row.get('due_id') else None,
                            'amount': float(row.get('amount') or 0),
                            'payment_method': row.get('payment_method', 'cash'),
                            'note': row.get('note') or None,
                            'paid_at': paid_at_obj,
                        }
                    )
                    counts['due_payments'] += 1

            # ═══════════════════════════════════════════
            # OPERATIONS APP
            # ═══════════════════════════════════════════

            # ── Expense categories ──
            if 'expense_categories.csv' in names:
                content = zf.read('expense_categories.csv').decode('utf-8')
                reader = csv.DictReader(io.StringIO(content))
                for row in reader:
                    ExpenseCategory.objects.update_or_create(
                        pk=int(row['id']),
                        defaults={
                            'name': row.get('name', ''),
                            'description': row.get('description') or None,
                        }
                    )
                    counts['expense_categories'] += 1

            # ── Staff ──
            if 'staff.csv' in names:
                content = zf.read('staff.csv').decode('utf-8')
                reader = csv.DictReader(io.StringIO(content))
                for row in reader:
                    Staff.objects.update_or_create(
                        pk=int(row['id']),
                        defaults={
                            'name': row.get('name', ''),
                            'phone': row.get('phone') or None,
                            'designation': row.get('designation') or None,
                            'salary': float(row.get('salary') or 0),
                            'is_active': to_bool(row.get('is_active'), True),
                        }
                    )
                    counts['staff'] += 1

            # ── Expenses ──
            if 'expenses.csv' in names:
                content = zf.read('expenses.csv').decode('utf-8')
                reader = csv.DictReader(io.StringIO(content))
                for row in reader:
                    expense_date_obj = timezone.now().date()
                    if row.get('expense_date'):
                        try:
                            expense_date_obj = datetime.strptime(row['expense_date'], '%Y-%m-%d').date()
                        except (ValueError, TypeError):
                            pass
                    Expense.objects.update_or_create(
                        pk=int(row['id']),
                        defaults={
                            'expense_id': row.get('expense_id', ''),
                            'category_id': int(row['category_id']) if row.get('category_id') else None,
                            'title': row.get('title', ''),
                            'amount': float(row.get('amount') or 0),
                            'payment_method': row.get('payment_method', 'cash'),
                            'expense_date': expense_date_obj,
                            'note': row.get('note') or None,
                            'reference': row.get('reference') or None,
                            'created_by_id': int(row['created_by_id']) if row.get('created_by_id') else None,
                        }
                    )
                    counts['expenses'] += 1

            # ── Attendance ──
            if 'attendances.csv' in names:
                content = zf.read('attendances.csv').decode('utf-8')
                reader = csv.DictReader(io.StringIO(content))
                for row in reader:
                    att_date_obj = timezone.now().date()
                    if row.get('date'):
                        try:
                            att_date_obj = datetime.strptime(row['date'], '%Y-%m-%d').date()
                        except (ValueError, TypeError):
                            pass
                    Attendance.objects.update_or_create(
                        pk=int(row['id']),
                        defaults={
                            'staff_id': int(row['staff_id']),
                            'date': att_date_obj,
                            'status': row.get('status', 'present'),
                            'note': row.get('note') or None,
                        }
                    )
                    counts['attendances'] += 1

            # ── Salary payments ──
            if 'salary_payments.csv' in names:
                content = zf.read('salary_payments.csv').decode('utf-8')
                reader = csv.DictReader(io.StringIO(content))
                for row in reader:
                    paid_at_obj = timezone.now()
                    if row.get('paid_at'):
                        try:
                            raw = row['paid_at']
                            if 'T' in raw:
                                paid_at_obj = datetime.fromisoformat(raw)
                            else:
                                paid_at_obj = datetime.strptime(raw, '%Y-%m-%d')
                                paid_at_obj = timezone.make_aware(paid_at_obj)
                        except (ValueError, TypeError):
                            pass
                    SalaryPayment.objects.update_or_create(
                        pk=int(row['id']),
                        defaults={
                            'staff_id': int(row['staff_id']),
                            'amount': float(row.get('amount') or 0),
                            'month': int(row.get('month') or 1),
                            'year': int(row.get('year') or timezone.now().year),
                            'note': row.get('note') or None,
                            'paid_at': paid_at_obj,
                        }
                    )
                    counts['salary_payments'] += 1

        log_activity(request.user, 'backup_import', f'Imported CSV backup: {counts}', 'Database', None)

        return JsonResponse({
            'success': True,
            'message': (
                f"Backup imported — "
                f"Warranty: {counts['suppliers']} suppliers, {counts['couriers']} couriers, "
                f"{counts['warranties']} warranties, {counts['dispatches']} dispatches, "
                f"{counts['dispatch_items']} items · "
                f"Due: {counts['due_customers']} customers, {counts['dues']} dues, "
                f"{counts['due_items']} items, {counts['due_payments']} payments · "
                f"Operations: {counts['expense_categories']} categories, {counts['staff']} staff, "
                f"{counts['expenses']} expenses, {counts['attendances']} attendances, "
                f"{counts['salary_payments']} salary payments."
            ),
            'counts': counts,
        })
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)}, status=400)
