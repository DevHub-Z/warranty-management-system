from django.shortcuts import render, get_object_or_404, redirect
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import JsonResponse
from django.utils import timezone
from django.urls import reverse
from collections import OrderedDict

from warranty.models import (
    Warranty, Dispatch, DispatchItem, Supplier, Courier, ShopSettings,
)
from warranty.forms import DispatchForm
from warranty.views.activity_views import log_activity


# ============================================================
# APPROVED WARRANTY LIST — ready to dispatch
# ============================================================
@login_required
def approved_warranty_list(request):
    query = request.GET.get('q', '').strip()
    supplier_filter = request.GET.get('supplier', '').strip()

    warranties = Warranty.objects.filter(
        status='approved',
        supplier__isnull=False,
    ).select_related('supplier')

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

    if supplier_filter:
        warranties = warranties.filter(supplier_id=supplier_filter)

    warranties = warranties.order_by('-approved_at', '-created_at')

    paginator = Paginator(warranties, 15)
    page_obj = paginator.get_page(request.GET.get('page'))

    all_suppliers = Supplier.objects.filter(
        is_active=True,
        warranties__status='approved',
    ).distinct().order_by('name')

    total_approved = Warranty.objects.filter(status='approved', supplier__isnull=False).count()
    total_dispatched = Warranty.objects.filter(
        status='approved',
        dispatch_items__isnull=False,
    ).distinct().count()
    total_ready = total_approved - total_dispatched

    context = {
        'page_obj': page_obj,
        'query': query,
        'supplier_filter': supplier_filter,
        'all_suppliers': all_suppliers,
        'total_approved': total_approved,
        'total_dispatched': total_dispatched,
        'total_ready': total_ready,
    }
    return render(request, 'warranty/approved_warranty_list.html', context)


# ============================================================
# DISPATCH LIST
# ============================================================
@login_required
def dispatch_list(request):
    query = request.GET.get('q', '').strip()
    status_filter = request.GET.get('status', '').strip()

    dispatches = Dispatch.objects.select_related('supplier', 'created_by').prefetch_related('items__warranty')

    if query:
        dispatches = dispatches.filter(
            Q(courier_name__icontains=query) |
            Q(tracking_number__icontains=query) |
            Q(supplier__name__icontains=query) |
            Q(items__warranty__invoice_number__icontains=query) |
            Q(items__warranty__product_name__icontains=query) |
            Q(items__warranty__customer_name__icontains=query)
        ).distinct()

    valid_item_status = ('pending', 'courier', 'supplier_received', 'supplier_to_shop', 'customer_delivered')
    if status_filter in valid_item_status:
        dispatches = dispatches.filter(items__status=status_filter).distinct()

    dispatches = dispatches.order_by('-created_at')

    paginator = Paginator(dispatches, 15)
    page_obj = paginator.get_page(request.GET.get('page'))

    counts = {
        'all': Dispatch.objects.count(),
        'pending': Dispatch.objects.filter(items__status='pending').distinct().count(),
        'courier': Dispatch.objects.filter(items__status='courier').distinct().count(),
        'supplier_received': Dispatch.objects.filter(items__status='supplier_received').distinct().count(),
        'supplier_to_shop': Dispatch.objects.filter(items__status='supplier_to_shop').distinct().count(),
        'customer_delivered': Dispatch.objects.filter(items__status='customer_delivered').distinct().count(),
    }

    context = {
        'page_obj': page_obj,
        'query': query,
        'status_filter': status_filter,
        'counts': counts,
    }
    return render(request, 'warranty/dispatch_list.html', context)


# ============================================================
# DISPATCH DETAIL
# ============================================================
@login_required
def dispatch_detail(request, pk):
    dispatch = get_object_or_404(Dispatch, pk=pk)

    items = (
        dispatch.items
        .select_related('warranty', 'warranty__supplier')
        .order_by('warranty__supplier__name', 'warranty__invoice_number')
    )

    groups = OrderedDict()
    for item in items:
        supplier = item.warranty.supplier
        key = supplier.pk if supplier else 0
        if key not in groups:
            groups[key] = {
                'supplier': supplier,
                'items': [],
                'total_qty': 0,
            }
        groups[key]['items'].append(item)
        groups[key]['total_qty'] += item.warranty.quantity

    shop = ShopSettings.load()
    courier = Courier.objects.filter(name=dispatch.courier_name).first()

    context = {
        'dispatch': dispatch,
        'groups': list(groups.values()),
        'shop': shop,
        'courier': courier,
    }
    return render(request, 'warranty/dispatch_detail.html', context)


# ============================================================
# DISPATCH TRACK — Supplier-wise (JSON)
# ============================================================
@login_required
def dispatch_track(request, pk):
    """Track modal — supplier-wise items. Flow ends at supplier_to_shop."""
    dispatch = get_object_or_404(Dispatch, pk=pk)

    TRACK_FLOW = ['pending', 'courier', 'supplier_received', 'supplier_to_shop']
    STEP_MAP = {
        'pending': 1,
        'courier': 2,
        'supplier_received': 3,
        'supplier_to_shop': 4,
        'customer_delivered': 4,
    }

    groups = OrderedDict()
    for item in dispatch.items.select_related('warranty', 'warranty__supplier'):
        sup = item.warranty.supplier
        key = sup.pk if sup else 0
        if key not in groups:
            groups[key] = {
                'supplier_id': sup.pk if sup else 0,
                'supplier_name': sup.name if sup else 'Unknown',
                'supplier_phone': sup.phone if sup else '',
                'items': [],
                'total_qty': 0,
                'status': None,
                'status_display': None,
                'status_step': 0,
                'can_advance': False,
                'next_status': None,
                'next_status_display': None,
                'needs_replace_form': False,
            }
        groups[key]['items'].append({
            'id': item.pk,
            'invoice': item.warranty.invoice_number,
            'product': item.warranty.product_name,
            'serial': item.old_serial_number,
            'new_serial': item.new_serial_number,
            'is_replaced': item.is_replaced,
            'qty': item.warranty.quantity,
            'status': item.status,
            'status_display': item.get_status_display(),
            'status_step': STEP_MAP.get(item.status, 0),
        })
        groups[key]['total_qty'] += item.warranty.quantity

    for g in groups.values():
        item_statuses = [it['status'] for it in g['items']]
        if len(set(item_statuses)) == 1:
            st = item_statuses[0]
            g['status'] = st
            g['status_display'] = dict(DispatchItem.STATUS_CHOICES).get(st, st)
            g['status_step'] = STEP_MAP.get(st, 0)

            if st in TRACK_FLOW:
                idx = TRACK_FLOW.index(st)
                if idx < len(TRACK_FLOW) - 1:
                    g['can_advance'] = True
                    g['next_status'] = TRACK_FLOW[idx + 1]
                    g['next_status_display'] = dict(DispatchItem.STATUS_CHOICES).get(g['next_status'])

            g['needs_replace_form'] = (st == 'supplier_received')
        else:
            g['status'] = 'mixed'
            g['status_display'] = 'Mixed'
            g['status_step'] = 0
            g['can_advance'] = False

    return JsonResponse({
        'success': True,
        'dispatch': {
            'id': dispatch.pk,
            'number': dispatch.dispatch_number,
            'courier': dispatch.courier_name or '',
            'tracking': dispatch.tracking_number or '',
            'status': dispatch.status,
            'status_display': dispatch.get_status_display(),
            'date': dispatch.dispatch_date.strftime('%d %b %Y') if dispatch.dispatch_date else '—',
            'total_products': dispatch.total_products,
            'total_qty': dispatch.total_qty,
            'supplier_count': len(groups),
        },
        'groups': list(groups.values()),
    })


# ============================================================
# SUPPLIER ADVANCE — Advance all items of a supplier (max: supplier_to_shop)
# ============================================================
@login_required
def supplier_advance(request, pk, supplier_pk):
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'Invalid method.'}, status=405)

    dispatch = get_object_or_404(Dispatch, pk=pk)
    items = dispatch.items.filter(warranty__supplier_id=supplier_pk)

    if not items.exists():
        return JsonResponse({'success': False, 'error': 'No items for this supplier.'}, status=400)

    TRACK_FLOW = ['pending', 'courier', 'supplier_received', 'supplier_to_shop']

    first_item = items.first()

    if first_item.status == 'customer_delivered':
        return JsonResponse({
            'success': False,
            'error': 'Already delivered to customer.'
        }, status=400)

    if first_item.status == 'supplier_to_shop':
        return JsonResponse({
            'success': False,
            'error': 'Already at "Supplier to Shop". Deliver to customer from Warranty List.'
        }, status=400)

    if first_item.status not in TRACK_FLOW:
        return JsonResponse({'success': False, 'error': 'Invalid status.'}, status=400)

    new_serial = request.POST.get('new_serial', '').strip()
    is_replaced = request.POST.get('is_replaced') in ('on', 'true', 'True', '1')

    idx = TRACK_FLOW.index(first_item.status)
    if idx >= len(TRACK_FLOW) - 1:
        return JsonResponse({
            'success': False,
            'error': 'Cannot advance. Deliver from Warranty List.'
        }, status=400)

    next_status = TRACK_FLOW[idx + 1]

    if first_item.status == 'supplier_received' and next_status == 'supplier_to_shop':
        if is_replaced and not new_serial:
            return JsonResponse({'success': False, 'error': 'New serial required for replacement.'}, status=400)

    updated = 0
    for item in items:
        if item.status not in TRACK_FLOW:
            continue
        item_idx = TRACK_FLOW.index(item.status)
        if item_idx >= len(TRACK_FLOW) - 1:
            continue

        item_next = TRACK_FLOW[item_idx + 1]
        item.status = item_next
        item.status_updated_at = timezone.now()

        if item_next == 'supplier_to_shop' and is_replaced and new_serial:
            item.new_serial_number = new_serial
            item.is_replaced = True
            try:
                w = item.warranty
                w.serial_number = new_serial
                w.save()
            except Exception:
                pass

        item.save(update_fields=['status', 'status_updated_at', 'new_serial_number', 'is_replaced'])
        updated += 1

    try:
        dispatch.sync_status_from_items()
    except Exception:
        pass

    if updated == 0:
        return JsonResponse({'success': False, 'error': 'No items could be advanced.'}, status=400)

    # Log activity
    log_activity(
        request.user,
        'dispatch_update',
        f"Advanced {updated} item(s) to '{dict(DispatchItem.STATUS_CHOICES).get(next_status)}'",
        'Dispatch',
        dispatch.pk,
    )

    return JsonResponse({
        'success': True,
        'message': f"{updated} item(s) advanced to '{dict(DispatchItem.STATUS_CHOICES).get(next_status, next_status)}'.",
        'new_status': next_status,
        'is_replaced': is_replaced,
    })


# ============================================================
# DISPATCH SLIP
# ============================================================
@login_required
def dispatch_slip(request, pk):
    dispatch = get_object_or_404(Dispatch, pk=pk)
    shop = ShopSettings.load()

    groups = OrderedDict()
    for item in dispatch.items.select_related('warranty', 'warranty__supplier'):
        supplier = item.warranty.supplier
        key = supplier.pk if supplier else 0
        if key not in groups:
            groups[key] = {
                'supplier': supplier,
                'items': [],
                'total_qty': 0,
            }
        groups[key]['items'].append(item)
        groups[key]['total_qty'] += item.warranty.quantity

    slips = list(groups.values())

    return render(request, 'warranty/dispatch_slip.html', {
        'dispatch': dispatch,
        'shop': shop,
        'slips': slips,
        'supplier_count': len(slips),
    })


# ============================================================
# DISPATCH ADVANCE (legacy — not used with supplier-wise)
# ============================================================
@login_required
def dispatch_advance(request, pk):
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'Invalid method.'}, status=405)

    dispatch = get_object_or_404(Dispatch, pk=pk)

    if not dispatch.can_advance():
        return JsonResponse({
            'success': False,
            'error': 'This dispatch is already delivered.'
        }, status=400)

    if dispatch.advance_status():
        return JsonResponse({
            'success': True,
            'message': f"Status updated to '{dispatch.get_status_display()}'.",
            'status': dispatch.status,
        })
    return JsonResponse({'success': False, 'error': 'Cannot advance status.'}, status=400)


# ============================================================
# DISPATCH DELETE
# ============================================================
@login_required
def dispatch_delete(request, pk):
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'Invalid method.'}, status=405)

    dispatch = get_object_or_404(Dispatch, pk=pk)
    num = dispatch.dispatch_number
    dispatch.delete()

    log_activity(
        request.user,
        'dispatch_delete',
        f"Deleted dispatch {num}",
        'Dispatch',
        pk,
    )

    return JsonResponse({'success': True, 'message': f"Dispatch '{num}' deleted."})


# ============================================================
# DISPATCH CREATE
# ============================================================
@login_required
def dispatch_create(request):
    if request.method == 'POST':
        warranty_ids = request.POST.getlist('warranty_ids')

        if not warranty_ids:
            return JsonResponse({'success': False, 'error': 'Please select at least one warranty.'}, status=400)

        warranties = Warranty.objects.filter(
            pk__in=warranty_ids,
            status='approved',
            supplier__isnull=False,
        ).select_related('supplier')

        if warranties.count() != len(warranty_ids):
            return JsonResponse({'success': False, 'error': 'Some warranties are invalid.'}, status=400)

        form = DispatchForm(request.POST)
        if not form.is_valid():
            errors = {}
            for field, field_errors in form.errors.items():
                errors[field] = [str(e) for e in field_errors]
            return JsonResponse({'success': False, 'errors': errors}, status=400)

        supplier_ids = set(warranties.values_list('supplier_id', flat=True))
        supplier = warranties.first().supplier if len(supplier_ids) == 1 else None

        dispatch = form.save(commit=False)
        dispatch.supplier = supplier
        dispatch.created_by = request.user
        dispatch.status = 'pending'
        if not dispatch.dispatch_date:
            dispatch.dispatch_date = timezone.now().date()
        dispatch.save()

        for w in warranties:
            DispatchItem.objects.create(dispatch=dispatch, warranty=w)

        # Log activity
        log_activity(
            request.user,
            'dispatch_create',
            f"Created dispatch with {warranties.count()} items — Courier: {dispatch.courier_name}",
            'Dispatch',
            dispatch.pk,
        )

        return JsonResponse({
            'success': True,
            'message': f"Dispatch created with {warranties.count()} item(s).",
            'dispatch_id': dispatch.pk,
            'redirect': reverse('warranty:dispatch_list'),
        })

    warranties = Warranty.objects.filter(
        status='approved',
        supplier__isnull=False,
        dispatch_items__isnull=True,
    ).select_related('supplier').order_by('-approved_at', '-created_at')

    form = DispatchForm()

    return render(request, 'warranty/dispatch_create.html', {
        'form': form,
        'warranties': warranties,
    })


# ============================================================
# DISPATCH EXPORT — Excel (.xlsx) + CSV
# ============================================================
@login_required
def dispatch_export(request):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from django.http import HttpResponse
    import csv

    fmt = request.GET.get('format', 'excel').lower()
    query = request.GET.get('q', '').strip()
    status_filter = request.GET.get('status', '').strip()

    dispatches = Dispatch.objects.select_related('supplier').prefetch_related(
        'items__warranty', 'items__warranty__supplier'
    )

    if query:
        dispatches = dispatches.filter(
            Q(courier_name__icontains=query) |
            Q(tracking_number__icontains=query) |
            Q(supplier__name__icontains=query) |
            Q(items__warranty__invoice_number__icontains=query) |
            Q(items__warranty__product_name__icontains=query) |
            Q(items__warranty__customer_name__icontains=query)
        ).distinct()

    valid_item_status = ('pending', 'courier', 'supplier_received', 'supplier_to_shop', 'customer_delivered')
    if status_filter in valid_item_status:
        dispatches = dispatches.filter(items__status=status_filter).distinct()

    dispatches = dispatches.order_by('-created_at')

    headers = [
        'Dispatch #', 'Courier', 'Tracking', 'Date', 'Status',
        'Supplier', 'Invoice #', 'Product', 'Serial', 'Qty',
        'Item Status', 'Customer', 'Phone',
    ]
    rows = []
    for d in dispatches:
        for item in d.items.all():
            w = item.warranty
            rows.append([
                d.dispatch_number,
                d.courier_name or '',
                d.tracking_number or '',
                d.dispatch_date.strftime('%Y-%m-%d') if d.dispatch_date else '',
                d.get_status_display(),
                w.supplier.name if w.supplier else '',
                w.invoice_number,
                w.product_name,
                item.old_serial_number or w.serial_number,
                w.quantity,
                item.get_status_display(),
                w.customer_name,
                w.customer_phone,
            ])

    if fmt == 'csv':
        response = HttpResponse(content_type='text/csv')
        response['Content-Disposition'] = 'attachment; filename="dispatches.csv"'
        writer = csv.writer(response)
        writer.writerow(headers)
        for row in rows:
            writer.writerow(row)
        return response

    wb = Workbook()
    ws = wb.active
    ws.title = 'Dispatches'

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
    response['Content-Disposition'] = 'attachment; filename="dispatches.xlsx"'
    wb.save(response)
    return response


# ============================================================
# DISPATCH DETAIL JSON — for view modal (supplier-wise)
# ============================================================
@login_required
def dispatch_detail_json(request, pk):
    """JSON data for view details modal — supplier-wise items."""
    dispatch = get_object_or_404(Dispatch, pk=pk)

    groups = OrderedDict()
    for item in dispatch.items.select_related('warranty', 'warranty__supplier'):
        sup = item.warranty.supplier
        key = sup.pk if sup else 0
        if key not in groups:
            groups[key] = {
                'supplier_id': sup.pk if sup else 0,
                'supplier_name': sup.name if sup else 'Unknown',
                'supplier_phone': sup.phone if sup else '',
                'items': [],
                'total_qty': 0,
            }
        w = item.warranty
        groups[key]['items'].append({
            'id': item.pk,
            'invoice': w.invoice_number,
            'product': w.product_name,
            'serial': item.old_serial_number or w.serial_number,
            'new_serial': item.new_serial_number,
            'is_replaced': item.is_replaced,
            'problem': w.problem_description or '',
            'customer': w.customer_name,
            'phone': w.customer_phone,
            'qty': w.quantity,
        })
        groups[key]['total_qty'] += w.quantity

    return JsonResponse({
        'success': True,
        'dispatch': {
            'id': dispatch.pk,
            'number': dispatch.dispatch_number,
            'courier': dispatch.courier_name or '',
            'tracking': dispatch.tracking_number or '',
            'status': dispatch.status,
            'status_display': dispatch.get_status_display(),
            'date': dispatch.dispatch_date.strftime('%d %b %Y') if dispatch.dispatch_date else '—',
            'total_products': dispatch.total_products,
            'total_qty': dispatch.total_qty,
            'supplier_count': len(groups),
        },
        'groups': list(groups.values()),
    })