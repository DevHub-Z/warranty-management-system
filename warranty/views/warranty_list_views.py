from django.shortcuts import render, get_object_or_404, redirect
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Q
from django.utils import timezone
from warranty.models import Warranty, Supplier
from warranty.forms import WarrantyApproveForm


@login_required
def warranty_list(request):
    query = request.GET.get('q', '').strip()
    status_filter = request.GET.get('status', '').strip()
    sort = request.GET.get('sort', '-created_at').strip()

    warranties = Warranty.objects.select_related('supplier').all()

    if query:
        # Build search conditions
        conditions = Q(
            invoice_number__icontains=query
        ) | Q(
            product_name__icontains=query
        ) | Q(
            serial_number__icontains=query
        ) | Q(
            model_number__icontains=query
        ) | Q(
            customer_name__icontains=query
        ) | Q(
            customer_phone__icontains=query
        ) | Q(
            supplier__name__icontains=query
        )

        # If query is purely numeric, match invoice number with padding
        # e.g., "100" → matches "WRT-000100"
        if query.isdigit():
            padded = f"{int(query):06d}"
            conditions |= Q(invoice_number__icontains=padded)

        warranties = warranties.filter(conditions)

    if status_filter in ['pending', 'approved', 'active', 'expired', 'claimed']:
        warranties = warranties.filter(status=status_filter)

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
        'active': total_qs.filter(status='active').count(),
        'expired': total_qs.filter(status='expired').count(),
        'claimed': total_qs.filter(status='claimed').count(),
    }

    paginator = Paginator(warranties, 10)
    page_obj = paginator.get_page(request.GET.get('page'))

    all_suppliers = Supplier.objects.filter(is_active=True).order_by('name')

    context = {
        'page_obj': page_obj,
        'query': query,
        'status_filter': status_filter,
        'sort': sort,
        'counts': counts,
        'all_suppliers': all_suppliers,
        'today': timezone.now().date(),
    }
    return render(request, 'warranty/warranty_list.html', context)


# warranty_list_views.py এর শেষে যোগ করুন
from django.shortcuts import get_object_or_404, render
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from warranty.models import Warranty, ShopSettings


@login_required
def warranty_challan_partial(request, pk):
    """Return challan HTML fragment for modal."""
    warranty = get_object_or_404(Warranty, pk=pk)
    shop = ShopSettings.load()
    return render(request, 'warranty/warranty_challan_modal.html', {
        'warranty': warranty,
        'shop': shop,
    })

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


@login_required
def warranty_delete(request, pk):
    warranty = get_object_or_404(Warranty, pk=pk)
    if request.method == 'POST':
        invoice = warranty.invoice_number
        warranty.delete()
        messages.success(request, f"Warranty '{invoice}' deleted successfully.")
        return redirect('warranty:warranty_list')
    return render(request, 'warranty/warranty_confirm_delete.html', {'warranty': warranty})
    