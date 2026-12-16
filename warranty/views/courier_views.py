from django.shortcuts import render, get_object_or_404, redirect
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import JsonResponse

from warranty.models import Courier
from warranty.forms import CourierForm
from warranty.views.activity_views import log_activity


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
            Q(name__icontains=query) | Q(phone__icontains=query) | Q(email__icontains=query)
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

    return render(request, 'warranty/courier_list.html', {
        'page_obj': page_obj,
        'query': query,
        'status_filter': status_filter,
        'counts': counts,
        'form': CourierForm(),
    })


# ============================================================
# COURIER ADD
# ============================================================
@login_required
def courier_add(request):
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'Invalid method.'}, status=405)

    form = CourierForm(request.POST)
    if form.is_valid():
        c = form.save()

        log_activity(
            request.user,
            'courier_add',
            f"Added courier {c.name}",
            'Courier',
            c.pk,
        )

        return JsonResponse({
            'success': True,
            'message': f"Courier '{c.name}' added successfully.",
            'courier': {
                'id': c.pk, 'name': c.name, 'phone': c.phone, 'email': c.email,
                'address': c.address, 'tracking_url': c.tracking_url, 'is_active': c.is_active,
            }
        })

    errors = {f: [str(e) for e in errs] for f, errs in form.errors.items()}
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

            log_activity(
                request.user,
                'courier_update',
                f"Updated courier {c.name}",
                'Courier',
                c.pk,
            )

            return JsonResponse({
                'success': True,
                'message': f"Courier '{c.name}' updated.",
                'courier': {
                    'id': c.pk, 'name': c.name, 'phone': c.phone, 'email': c.email,
                    'address': c.address, 'tracking_url': c.tracking_url, 'is_active': c.is_active,
                }
            })

        errors = {f: [str(e) for e in errs] for f, errs in form.errors.items()}
        return JsonResponse({'success': False, 'errors': errors}, status=400)

    return JsonResponse({
        'success': True,
        'courier': {
            'id': courier.pk, 'name': courier.name, 'phone': courier.phone, 'email': courier.email,
            'address': courier.address, 'tracking_url': courier.tracking_url, 'is_active': courier.is_active,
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

    log_activity(
        request.user,
        'courier_delete',
        f"Deleted courier {name}",
        'Courier',
        pk,
    )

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
            'id': courier.pk, 'name': courier.name, 'phone': courier.phone, 'email': courier.email,
            'address': courier.address, 'tracking_url': courier.tracking_url, 'is_active': courier.is_active,
            'created_at': courier.created_at.strftime('%d %b %Y, %H:%M'),
            'updated_at': courier.updated_at.strftime('%d %b %Y, %H:%M'),
        }
    })