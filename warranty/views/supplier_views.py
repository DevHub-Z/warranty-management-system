from django.shortcuts import render, redirect, get_object_or_404
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Q

from warranty.forms import SupplierForm
from warranty.models import Supplier
from warranty.views.activity_views import log_activity


@login_required
def supplier_list(request):
    """List all suppliers with search and pagination."""
    query = request.GET.get('q', '').strip()
    suppliers = Supplier.objects.all()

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

    return render(request, 'warranty/supplier_add.html', {'form': form, 'is_edit': True, 'supplier': supplier})


@login_required
def supplier_delete(request, pk):
    """Delete a supplier."""
    supplier = get_object_or_404(Supplier, pk=pk)
    if request.method == 'POST':
        name = supplier.name
        supplier.delete()

        log_activity(
            request.user,
            'supplier_delete',
            f"Deleted supplier {name}",
            'Supplier',
            pk,
        )

        messages.success(request, f"Supplier '{name}' deleted.")
        return redirect('warranty:supplier_list')
    return render(request, 'warranty/supplier_confirm_delete.html', {'supplier': supplier})