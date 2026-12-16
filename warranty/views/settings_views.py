import json
import csv
import io
import zipfile
from datetime import datetime

from django.shortcuts import render, redirect, get_object_or_404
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
        'warranties': Warranty.objects.count(),
        'suppliers': Supplier.objects.count(),
        'couriers': Courier.objects.count(),
        'dispatches': Dispatch.objects.count(),
        'dispatch_items': DispatchItem.objects.count(),
    }

    return render(request, 'warranty/settings.html', {
        'form': form,
        'shop': shop,
        'stats': stats,
    })


# ============================================================
# BACKUP — Export JSON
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
    }

    for s in ShopSettings.objects.all():
        data['shop_settings'].append({
            'name': s.name, 'address': s.address, 'phone': s.phone,
            'email': s.email, 'footer_note': s.footer_note,
        })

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

    response = HttpResponse(
        json.dumps(data, indent=2, ensure_ascii=False),
        content_type='application/json'
    )
    response['Content-Disposition'] = (
        f'attachment; filename="backup_{timezone.now().strftime("%Y%m%d_%H%M%S")}.json"'
    )
    return response


# ============================================================
# BACKUP — Export CSV (ZIP)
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

    zf.close()

    response = HttpResponse(buffer.getvalue(), content_type='application/zip')
    response['Content-Disposition'] = (
        f'attachment; filename="backup_csv_{timezone.now().strftime("%Y%m%d_%H%M%S")}.zip"'
    )
    return response


# ============================================================
# DATABASE — Clear all data (admin only)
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
        DispatchItem.objects.all().delete()
        Dispatch.objects.all().delete()
        Warranty.objects.all().delete()
        Supplier.objects.all().delete()
        Courier.objects.all().delete()

        tables = [
            'warranty_dispatchitem', 'warranty_dispatch', 'warranty_warranty',
            'warranty_supplier', 'warranty_courier',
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
            'message': 'All data cleared. IDs will start from 1.',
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
# BACKUP IMPORT — JSON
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
    }

    try:
        if data.get('shop_settings'):
            s = ShopSettings.load()
            ss = data['shop_settings'][0]
            s.name = ss.get('name', s.name)
            s.address = ss.get('address', s.address)
            s.phone = ss.get('phone', s.phone)
            s.email = ss.get('email', s.email)
            s.footer_note = ss.get('footer_note', s.footer_note)
            s.save()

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

        log_activity(request.user, 'backup_import', f'Imported JSON backup: {counts}', 'Database', None)

        return JsonResponse({
            'success': True,
            'message': (
                f"Backup imported: {counts['suppliers']} suppliers, "
                f"{counts['couriers']} couriers, {counts['warranties']} warranties, "
                f"{counts['dispatches']} dispatches, {counts['dispatch_items']} items."
            ),
            'counts': counts,
        })
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)}, status=400)


# ============================================================
# BACKUP IMPORT — CSV (ZIP)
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
    }

    try:
        with zipfile.ZipFile(file, 'r') as zf:
            names = zf.namelist()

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
                            'is_active': row.get('is_active', 'True') == 'True',
                        }
                    )
                    counts['suppliers'] += 1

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
                            'is_active': row.get('is_active', 'True') == 'True',
                        }
                    )
                    counts['couriers'] += 1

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
                            'delivered_to_customer': row.get('delivered_to_customer', 'False') == 'True',
                        }
                    )
                    counts['warranties'] += 1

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
                            'is_replaced': row.get('is_replaced', 'False') == 'True',
                            'status': row.get('status', 'pending'),
                        }
                    )
                    counts['dispatch_items'] += 1

        log_activity(request.user, 'backup_import', f'Imported CSV backup: {counts}', 'Database', None)

        return JsonResponse({
            'success': True,
            'message': (
                f"Backup imported: {counts['suppliers']} suppliers, "
                f"{counts['couriers']} couriers, {counts['warranties']} warranties, "
                f"{counts['dispatches']} dispatches, {counts['dispatch_items']} items."
            ),
            'counts': counts,
        })
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)}, status=400)

# ===========================================ENd=======================
