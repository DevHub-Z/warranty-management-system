from django.shortcuts import render, get_object_or_404, redirect
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Q
from django.db import IntegrityError
from django.utils import timezone
from django.http import HttpResponse, JsonResponse
from django.views.decorators.http import require_POST

from warranty.models import (
    Warranty, Supplier, Dispatch, DispatchItem, ShopSettings, Courier,
)
from warranty.forms import WarrantyApproveForm
from warranty.views.activity_views import log_activity


# ============================================================
# WARRANTY LIST
# ============================================================
@login_required
def warranty_list(request):
    query = request.GET.get('q', '').strip()
    status_filter = request.GET.get('status', '').strip()
    sort = request.GET.get('sort', 'newest').strip()

    warranties = Warranty.objects.select_related('supplier').prefetch_related(
        'dispatch_items__dispatch'
    ).all()

    if query:
        warranties = warranties.filter(
            Q(invoice_number__icontains=query) |
            Q(product_name__icontains=query) |
            Q(serial_number__icontains=query) |
            Q(model_number__icontains=query) |
            Q(customer_name__icontains=query) |
            Q(customer_phone__icontains=query) |
            Q(supplier__name__icontains=query)
        )

    if status_filter == 'pending':
        warranties = warranties.filter(status='pending')
    elif status_filter == 'approved':
        warranties = warranties.filter(status='approved')
    elif status_filter == 'claimed':
        warranties = warranties.filter(delivered_to_customer=True)

    allowed_sorts = {
        'newest': '-created_at',
        'oldest': 'created_at',
        'expiry_soon': 'expiry_date',
        'expiry_late': '-expiry_date',
        'product_az': 'product_name',
    }
    warranties = warranties.order_by(allowed_sorts.get(sort, '-created_at'))

    total_qs = Warranty.objects.all()
    counts = {
        'all': total_qs.count(),
        'pending': total_qs.filter(status='pending').count(),
        'approved': total_qs.filter(status='approved').count(),
        'claimed': total_qs.filter(delivered_to_customer=True).count(),
    }

    paginator = Paginator(warranties, 10)
    page_obj = paginator.get_page(request.GET.get('page'))

    all_suppliers = Supplier.objects.filter(is_active=True).order_by('name')

    ready_for_delivery_count = Warranty.objects.filter(
        delivered_to_customer=False,
        dispatch_items__status__in=['supplier_to_shop', 'customer_delivered'],
    ).distinct().count()

    track_map = {}
    for w in page_obj:
        items = list(w.dispatch_items.all())
        if not items:
            track_map[w.pk] = {
                'stage_label': 'Not Dispatched',
                'color': 'slate',
                'old_serial': None,
                'new_serial': None,
                'is_replaced': False,
            }
        else:
            statuses = [it.status for it in items]
            stage_labels = {
                'pending': 'Pending',
                'courier': 'In Courier',
                'supplier_received': 'Supplier Received',
                'supplier_to_shop': 'Supplier → Shop',
                'customer_delivered': 'Customer Delivered',
            }
            stage_colors = {
                'pending': 'slate',
                'courier': 'blue',
                'supplier_received': 'amber',
                'supplier_to_shop': 'teal',
                'customer_delivered': 'emerald',
            }
            if len(set(statuses)) == 1:
                st = statuses[0]
                track_map[w.pk] = {
                    'stage_label': stage_labels.get(st, st),
                    'color': stage_colors.get(st, 'slate'),
                    'old_serial': None,
                    'new_serial': None,
                    'is_replaced': False,
                }
            else:
                track_map[w.pk] = {
                    'stage_label': 'Mixed',
                    'color': 'slate',
                    'old_serial': None,
                    'new_serial': None,
                    'is_replaced': False,
                }

            replaced_items = [it for it in items if it.is_replaced and it.new_serial_number]
            if replaced_items:
                track_map[w.pk]['old_serial'] = replaced_items[0].old_serial_number
                track_map[w.pk]['new_serial'] = replaced_items[0].new_serial_number
                track_map[w.pk]['is_replaced'] = True

    for w in page_obj:
        w.track = track_map.get(w.pk, {})

    context = {
        'page_obj': page_obj,
        'query': query,
        'status_filter': status_filter,
        'sort': sort,
        'counts': counts,
        'all_suppliers': all_suppliers,
        'today': timezone.now().date(),
        'ready_for_delivery_count': ready_for_delivery_count,
    }
    return render(request, 'warranty/warranty_list.html', context)




# ============================================================
# WARRANTY APPROVE
# ============================================================
@login_required
def warranty_approve(request, pk):
    warranty = get_object_or_404(Warranty, pk=pk)

    if warranty.status != 'pending':
        messages.warning(
            request,
            f"Only pending warranties can be approved. Current status: {warranty.get_status_display()}."
        )
        return redirect('warranty:warranty_list')

    if request.method == 'POST':
        form = WarrantyApproveForm(request.POST, instance=warranty)
        if form.is_valid():
            w = form.save(commit=False)
            w.status = 'approved'
            w.approved_at = timezone.now()
            w.approved_by = request.user
            w.save()

            log_activity(
                request.user,
                'warranty_approve',
                f"Approved warranty {w.invoice_number} — Supplier: {w.supplier.name}",
                'Warranty',
                w.pk,
            )

            messages.success(
                request,
                f"Warranty {w.invoice_number} approved. Supplier: {w.supplier.name}. "
                f"Ready for dispatch."
            )
            return redirect('warranty:warranty_list')
        else:
            messages.error(request, "Please select a supplier.")
    else:
        form = WarrantyApproveForm(instance=warranty)

    return render(request, 'warranty/warranty_approve.html', {
        'form': form,
        'warranty': warranty,
    })


# ============================================================
# WARRANTY DELETE
# ============================================================
@login_required
def warranty_delete(request, pk):
    warranty = get_object_or_404(Warranty, pk=pk)

    if request.method == 'POST':
        invoice = warranty.invoice_number
        dispatch_pks = set(warranty.dispatch_items.values_list('dispatch_id', flat=True))

        try:
            warranty.delete()
        except Exception as e:
            messages.error(request, f"Cannot delete: {e}")
            return redirect('warranty:warranty_list')

        log_activity(
            request.user,
            'warranty_delete',
            f"Deleted warranty {invoice}",
            'Warranty',
            pk,
        )

        for dpk in dispatch_pks:
            try:
                d = Dispatch.objects.get(pk=dpk)
                if not d.items.exists():
                    d.delete()
            except Dispatch.DoesNotExist:
                pass

        messages.success(request, f"Warranty '{invoice}' deleted successfully.")
        return redirect('warranty:warranty_list')

    return render(request, 'warranty/warranty_confirm_delete.html', {'warranty': warranty})


# ============================================================
# WARRANTY DELIVER — apply charge + mark delivered + sync dispatch
# ============================================================
@login_required
@require_POST
def warranty_deliver(request, pk):
    """Mark warranty as delivered + save mandatory delivery charge + sync dispatch items."""
    warranty = get_object_or_404(Warranty, pk=pk)

    if warranty.delivered_to_customer:
        return JsonResponse({'success': False, 'error': 'Already delivered.'}, status=400)

    if not warranty.is_ready_for_delivery:
        return JsonResponse({
            'success': False,
            'error': 'Items not yet ready. All items must reach "Supplier to Shop" status first.'
        }, status=400)

    charge_raw = (request.POST.get('delivery_charge') or '').strip()
    if charge_raw == '':
        return JsonResponse({
            'success': False,
            'error': 'Delivery charge is required. Please enter an amount.'
        }, status=400)

    try:
        charge = float(charge_raw)
    except (ValueError, TypeError):
        return JsonResponse({'success': False, 'error': 'Invalid charge amount.'}, status=400)

    if charge < 0:
        return JsonResponse({'success': False, 'error': 'Charge cannot be negative.'}, status=400)

    warranty.delivery_charge = charge
    warranty.delivered_to_customer = True
    warranty.delivery_date = timezone.now().date()
    warranty.status = 'claimed'
    warranty.save()

    affected_dispatches = []
    for di in warranty.dispatch_items.all():
        if di.status != 'customer_delivered':
            di.status = 'customer_delivered'
            di.status_updated_at = timezone.now()
            di.save(update_fields=['status', 'status_updated_at'])
        affected_dispatches.append(di.dispatch)

    for d in set(affected_dispatches):
        try:
            d.sync_status_from_items()
        except Exception:
            pass

    log_activity(
        request.user,
        'warranty_deliver',
        f"Delivered warranty {warranty.invoice_number} — Charge: ৳{charge:.2f}",
        'Warranty',
        warranty.pk,
    )

    return JsonResponse({
        'success': True,
        'message': f"Warranty '{warranty.invoice_number}' delivered. Charge: ৳{charge:.2f}",
    })


# ============================================================
# WARRANTY EXPORT — Excel + CSV
# ============================================================
@login_required
def warranty_export(request):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    import csv

    fmt = request.GET.get('format', 'excel').lower()
    query = request.GET.get('q', '').strip()
    status_filter = request.GET.get('status', '').strip()

    warranties = Warranty.objects.select_related('supplier').prefetch_related('dispatch_items')

    if query:
        warranties = warranties.filter(
            Q(invoice_number__icontains=query) |
            Q(product_name__icontains=query) |
            Q(serial_number__icontains=query) |
            Q(model_number__icontains=query) |
            Q(customer_name__icontains=query) |
            Q(customer_phone__icontains=query) |
            Q(supplier__name__icontains=query)
        )

    if status_filter == 'pending':
        warranties = warranties.filter(status='pending')
    elif status_filter == 'approved':
        warranties = warranties.filter(status='approved')
    elif status_filter == 'claimed':
        warranties = warranties.filter(delivered_to_customer=True)

    warranties = warranties.order_by('-created_at')

    headers = [
        'Invoice #', 'Product', 'Model', 'Serial', 'Qty',
        'Customer', 'Phone',
        'Supplier', 'Purchase Date', 'Duration', 'Expiry Date',
        'Warranty Status', 'Delivered', 'Delivery Date', 'Charge',
        'Problem', 'Note',
    ]

    rows = []
    for w in warranties:
        rows.append([
            w.invoice_number,
            w.product_name,
            w.model_number or '',
            w.serial_number,
            w.quantity,
            w.customer_name,
            w.customer_phone,
            w.supplier.name if w.supplier else '',
            w.purchase_date.strftime('%Y-%m-%d') if w.purchase_date else '',
            f"{w.duration_value} {w.get_duration_unit_display()}",
            w.expiry_date.strftime('%Y-%m-%d') if w.expiry_date else '',
            w.get_status_display(),
            'Yes' if w.delivered_to_customer else 'No',
            w.delivery_date.strftime('%Y-%m-%d') if w.delivery_date else '',
            float(w.delivery_charge or 0),
            w.problem_description or '',
            w.note or '',
        ])

    if fmt == 'csv':
        response = HttpResponse(content_type='text/csv')
        response['Content-Disposition'] = 'attachment; filename="warranties.csv"'
        writer = csv.writer(response)
        writer.writerow(headers)
        for row in rows:
            writer.writerow(row)
        return response

    wb = Workbook()
    ws = wb.active
    ws.title = 'Warranties'

    header_font = Font(bold=True, color='FFFFFF', size=11)
    header_fill = PatternFill(start_color='4F46E5', end_color='4F46E5', fill_type='solid')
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
    response['Content-Disposition'] = 'attachment; filename="warranties.xlsx"'
    wb.save(response)
    return response


# ============================================================
# WARRANTY CHALLAN PARTIAL — single warranty (for modal)
# ============================================================
@login_required
def warranty_challan_partial(request, pk):
    """Return single-warranty challan HTML fragment for modal."""
    warranty = get_object_or_404(Warranty, pk=pk)
    shop = ShopSettings.load()

    dispatch_item = warranty.dispatch_items.select_related('dispatch').first()
    dispatch = dispatch_item.dispatch if dispatch_item else None

    return render(request, 'warranty/warranty_challan_modal.html', {
        'warranty': warranty,
        'dispatch': dispatch,
        'shop': shop,
    })


# ============================================================
# DISPATCH CHALLAN PARTIAL — supplier-wise grouping (for modal)
# ============================================================
@login_required
def dispatch_challan_partial(request, pk):
    """Return supplier-grouped challan HTML fragment for dispatch modal."""
    dispatch = get_object_or_404(Dispatch, pk=pk)
    shop = ShopSettings.load()
    courier = Courier.objects.filter(name=dispatch.courier_name).first()

    from collections import OrderedDict
    groups = OrderedDict()
    for item in dispatch.items.select_related('warranty', 'warranty__supplier'):
        sup = item.warranty.supplier
        key = sup.pk if sup else 0
        if key not in groups:
            groups[key] = {
                'supplier': sup,
                'items': [],
                'total_qty': 0,
            }
        groups[key]['items'].append(item)
        groups[key]['total_qty'] += item.warranty.quantity

    return render(request, 'warranty/dispatch_challan_partial.html', {
        'dispatch': dispatch,
        'groups': list(groups.values()),
        'shop': shop,
        'courier': courier,
    })


# ============================================================
# QUICK ADD SUPPLIER — AJAX from approve modal
# ============================================================
@login_required
@require_POST
def quick_add_supplier(request):
    """Quick-add supplier via AJAX from approve modal."""
    name = (request.POST.get('name') or '').strip()
    phone = (request.POST.get('phone') or '').strip()
    email = (request.POST.get('email') or '').strip()
    contact_person = (request.POST.get('contact_person') or '').strip()
    address = (request.POST.get('address') or '').strip()

    if not name:
        return JsonResponse({'success': False, 'error': 'Supplier name is required.'})
    if not phone:
        return JsonResponse({'success': False, 'error': 'Phone is required.'})

    # শুধু মডেলে যে ফিল্ড আছে সেগুলোই দিন
    create_kwargs = {
        'name': name,
        'phone': phone,
    }
    if email:
        create_kwargs['email'] = email
    if contact_person:
        create_kwargs['contact_person'] = contact_person
    if address:
        create_kwargs['address'] = address

    try:
        supplier = Supplier.objects.create(**create_kwargs)
    except IntegrityError:
        existing = Supplier.objects.filter(phone=phone).first()
        if existing:
            return JsonResponse({
                'success': True,
                'supplier': {
                    'id': existing.pk,
                    'name': existing.name,
                    'phone': existing.phone,
                },
                'existing': True,
            })
        return JsonResponse({'success': False, 'error': 'Duplicate phone number.'})
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)})

    return JsonResponse({
        'success': True,
        'supplier': {
            'id': supplier.pk,
            'name': supplier.name,
            'phone': supplier.phone,
        },
    })

# warranty/views/warranty_add_views.py

