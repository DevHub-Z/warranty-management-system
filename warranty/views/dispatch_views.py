from django.shortcuts import render, get_object_or_404, redirect
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import JsonResponse
from django.utils import timezone
from django.urls import reverse

from warranty.models import Warranty, Dispatch, DispatchItem, Supplier, Courier
from warranty.forms import CourierForm, DispatchForm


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
# DISPATCH LIST — created dispatches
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

    if status_filter in ('pending', 'in_courier', 'delivered'):
        dispatches = dispatches.filter(status=status_filter)

    dispatches = dispatches.order_by('-created_at')

    paginator = Paginator(dispatches, 15)
    page_obj = paginator.get_page(request.GET.get('page'))

    counts = {
        'all': Dispatch.objects.count(),
        'pending': Dispatch.objects.filter(status='pending').count(),
        'in_courier': Dispatch.objects.filter(status='in_courier').count(),
        'delivered': Dispatch.objects.filter(status='delivered').count(),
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
    from collections import OrderedDict
    from warranty.models import ShopSettings

    dispatch = get_object_or_404(Dispatch, pk=pk)

    items = (
        dispatch.items
        .select_related('warranty', 'warranty__supplier')
        .order_by('warranty__supplier__name', 'warranty__invoice_number')
    )

    # Supplier-wise grouping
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
# DISPATCH ADVANCE STATUS
# ============================================================
@login_required
def dispatch_advance(request, pk):
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'Invalid method.'}, status=405)
    dispatch = get_object_or_404(Dispatch, pk=pk)
    if dispatch.advance_status():
        return JsonResponse({'success': True, 'message': f"Status updated to '{dispatch.get_status_display()}'."})
    return JsonResponse({'success': False, 'error': 'Cannot advance status.'}, status=400)


# ============================================================
# DISPATCH DELETE (whole dispatch)
# ============================================================
@login_required
def dispatch_delete(request, pk):
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'Invalid method.'}, status=405)
    dispatch = get_object_or_404(Dispatch, pk=pk)
    num = dispatch.dispatch_number
    dispatch.delete()
    return JsonResponse({'success': True, 'message': f"Dispatch '{num}' deleted."})


# ============================================================
# DISPATCH CREATE — from selected approved warranties
# ============================================================
@login_required
def dispatch_create(request):
    if request.method == 'POST':
        warranty_ids = request.POST.getlist('warranty_ids')
        if not warranty_ids:
            return JsonResponse({
                'success': False,
                'error': 'Please select at least one warranty.'
            }, status=400)

        warranties = Warranty.objects.filter(
            pk__in=warranty_ids,
            status='approved',
            supplier__isnull=False,
        ).select_related('supplier')

        if warranties.count() != len(warranty_ids):
            return JsonResponse({
                'success': False,
                'error': 'Some selected warranties are invalid or no longer approved.'
            }, status=400)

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

    context = {
        'form': form,
        'warranties': warranties,
    }
    return render(request, 'warranty/dispatch_create.html', context)


# ============================================================
# COURIER LIST
# ============================================================
@login_required
def courier_list(request):
    query = request.GET.get('q', '').strip()
    status_filter = request.GET.get('status', '').strip()

    couriers = Courier.objects.all()

    if query:
        couriers = couriers.filter(
            Q(name__icontains=query) |
            Q(phone__icontains=query) |
            Q(email__icontains=query)
        )

    if status_filter == 'active':
        couriers = couriers.filter(is_active=True)
    elif status_filter == 'inactive':
        couriers = couriers.filter(is_active=False)

    couriers = couriers.order_by('-created_at')

    paginator = Paginator(couriers, 10)
    page_obj = paginator.get_page(request.GET.get('page'))

    counts = {
        'all': Courier.objects.count(),
        'active': Courier.objects.filter(is_active=True).count(),
        'inactive': Courier.objects.filter(is_active=False).count(),
    }

    form = CourierForm()

    context = {
        'page_obj': page_obj,
        'query': query,
        'status_filter': status_filter,
        'counts': counts,
        'form': form,
    }
    return render(request, 'warranty/courier_list.html', context)


# ============================================================
# COURIER ADD
# ============================================================
@login_required
def courier_add(request):
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'Invalid method.'}, status=405)

    form = CourierForm(request.POST)
    if form.is_valid():
        courier = form.save()
        return JsonResponse({
            'success': True,
            'message': f"Courier '{courier.name}' added successfully.",
            'courier': {
                'id': courier.pk,
                'name': courier.name,
                'phone': courier.phone,
                'email': courier.email,
                'address': courier.address,
                'tracking_url': courier.tracking_url,
                'is_active': courier.is_active,
            }
        })
    else:
        errors = {}
        for field, field_errors in form.errors.items():
            errors[field] = [str(e) for e in field_errors]
        return JsonResponse({'success': False, 'errors': errors}, status=400)


# ============================================================
# COURIER EDIT
# ============================================================
@login_required
def courier_edit(request, pk):
    courier = get_object_or_404(Courier, pk=pk)

    if request.method == 'POST':
        form = CourierForm(request.POST, instance=courier)
        if form.is_valid():
            c = form.save()
            return JsonResponse({
                'success': True,
                'message': f"Courier '{c.name}' updated successfully.",
                'courier': {
                    'id': c.pk,
                    'name': c.name,
                    'phone': c.phone,
                    'email': c.email,
                    'address': c.address,
                    'tracking_url': c.tracking_url,
                    'is_active': c.is_active,
                }
            })
        else:
            errors = {}
            for field, field_errors in form.errors.items():
                errors[field] = [str(e) for e in field_errors]
            return JsonResponse({'success': False, 'errors': errors}, status=400)

    return JsonResponse({
        'success': True,
        'courier': {
            'id': courier.pk,
            'name': courier.name,
            'phone': courier.phone,
            'email': courier.email,
            'address': courier.address,
            'tracking_url': courier.tracking_url,
            'is_active': courier.is_active,
        }
    })


# ============================================================
# COURIER DELETE
# ============================================================
@login_required
def courier_delete(request, pk):
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'Invalid method.'}, status=405)

    courier = get_object_or_404(Courier, pk=pk)
    name = courier.name
    courier.delete()
    return JsonResponse({'success': True, 'message': f"Courier '{name}' deleted."})


# ============================================================
# COURIER VIEW
# ============================================================
@login_required
def courier_view(request, pk):
    courier = get_object_or_404(Courier, pk=pk)
    return JsonResponse({
        'success': True,
        'courier': {
            'id': courier.pk,
            'name': courier.name,
            'phone': courier.phone,
            'email': courier.email,
            'address': courier.address,
            'tracking_url': courier.tracking_url,
            'is_active': courier.is_active,
            'created_at': courier.created_at.strftime('%d %b %Y, %H:%M'),
            'updated_at': courier.updated_at.strftime('%d %b %Y, %H:%M'),
        }
    })