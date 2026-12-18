# warranty/views/supplier_views.py

from django.shortcuts import render, redirect, get_object_or_404
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import IntegrityError
from django.db.models import Q
from django.http import JsonResponse
from django.views.decorators.http import require_POST

from warranty.forms import SupplierForm
from warranty.models import Supplier
from warranty.views.activity_views import log_activity


# ============================================================
# SUPPLIER LIST
# ============================================================
@login_required
def supplier_list(request):
    """List all suppliers with search and pagination."""
    query = request.GET.get('q', '').strip()
    suppliers = Supplier.objects.all().order_by('name')

    if query:
        suppliers = suppliers.filter(
            Q(name__icontains=query) |
            Q(contact_person__icontains=query) |
            Q(phone__icontains=query) |
            Q(email__icontains=query)
        )

    paginator = Paginator(suppliers, 10)
    page_obj = paginator.get_page(request.GET.get('page'))

    context = {
        'page_obj': page_obj,
        'query': query,
        'total_count': suppliers.count(),
    }
    return render(request, 'warranty/supplier_list.html', context)


# ============================================================
# SUPPLIER ADD
# ============================================================
@login_required
def supplier_add(request):
    """Create a new supplier."""
    if request.method == 'POST':
        form = SupplierForm(request.POST)
        if form.is_valid():
            supplier = form.save()

            log_activity(
                request.user,
                'supplier_add',
                f"Added supplier {supplier.name}",
                'Supplier',
                supplier.pk,
            )

            messages.success(request, f"Supplier '{supplier.name}' added successfully.")
            return redirect('warranty:supplier_list')
        else:
            messages.error(request, "Please correct the errors below.")
    else:
        form = SupplierForm()

    return render(request, 'warranty/supplier_add.html', {'form': form, 'is_edit': False})


# ============================================================
# SUPPLIER EDIT
# ============================================================
@login_required
def supplier_edit(request, pk):
    """Edit an existing supplier."""
    supplier = get_object_or_404(Supplier, pk=pk)

    if request.method == 'POST':
        form = SupplierForm(request.POST, instance=supplier)
        if form.is_valid():
            supplier = form.save()

            log_activity(
                request.user,
                'supplier_update',
                f"Updated supplier {supplier.name}",
                'Supplier',
                supplier.pk,
            )

            messages.success(request, f"Supplier '{supplier.name}' updated.")
            return redirect('warranty:supplier_list')
        else:
            messages.error(request, "Please correct the errors below.")
    else:
        form = SupplierForm(instance=supplier)

    return render(request, 'warranty/supplier_add.html', {
        'form': form,
        'is_edit': True,
        'supplier': supplier,
    })


# ============================================================
# SUPPLIER DELETE — AJAX
# ============================================================
@login_required
@require_POST
def supplier_delete(request, pk):
    """Delete a supplier via AJAX."""
    supplier = get_object_or_404(Supplier, pk=pk)
    name = supplier.name

    try:
        supplier.delete()
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)}, status=400)

    log_activity(
        request.user,
        'supplier_delete',
        f"Deleted supplier {name}",
        'Supplier',
        pk,
    )

    return JsonResponse({
        'success': True,
        'message': f"Supplier '{name}' deleted.",
    })


# ============================================================
# QUICK ADD SUPPLIER — AJAX (from approve modal)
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

    # শুধু মডেলে যে ফিল্ড আছে সেগুলোই দিন (নিরাপদ)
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
        # phone unique — already exists হলে existing রিটার্ন করি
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