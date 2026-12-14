from django.shortcuts import render, redirect, get_object_or_404
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from warranty.forms import WarrantyForm
from warranty.models import Warranty, ShopSettings


@login_required
def warranty_add(request):
    """Add a new warranty (status=pending). Supplier assigned later via approval."""
    if request.method == 'POST':
        form = WarrantyForm(request.POST, request.FILES)
        if form.is_valid():
            warranty = form.save(commit=False)
            warranty.status = 'pending'
            warranty.save()
            messages.success(
                request,
                f"Warranty {warranty.invoice_number} created as PENDING. "
                f"Approve it from the warranty list to assign a supplier."
            )
            return redirect('warranty:warranty_list')
        else:
            messages.error(request, "Please correct the errors below.")
    else:
        form = WarrantyForm()

    return render(request, 'warranty/warranty_add.html', {'form': form})


@login_required
def invoice_view(request, pk):
    """Printable customer invoice for a warranty."""
    warranty = get_object_or_404(Warranty, pk=pk)
    shop = ShopSettings.load()
    return render(request, 'warranty/invoice.html', {
        'warranty': warranty,
        'shop': shop,
    })