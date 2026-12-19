from django.shortcuts import render
from django.contrib.auth.decorators import login_required
from django.db.models import Q

from warranty.models import Warranty, Dispatch, DispatchItem, Supplier, Courier
from due.models import Customer as DueCustomer, Due as DueRecord, DuePayment


@login_required
def global_search(request):
    """Global search across warranties, dispatches, suppliers, couriers, and dues."""
    q = request.GET.get('q', '').strip()

    warranties = Warranty.objects.none()
    dispatches = Dispatch.objects.none()
    suppliers = Supplier.objects.none()
    couriers = Courier.objects.none()

    # ── Due app ──
    due_customers = DueCustomer.objects.none()
    due_records = DueRecord.objects.none()
    due_payments = DuePayment.objects.none()

    total_results = 0

    if q:
        # ---- Warranties ----
        warranties = Warranty.objects.filter(
            Q(invoice_number__icontains=q) |
            Q(product_name__icontains=q) |
            Q(serial_number__icontains=q) |
            Q(model_number__icontains=q) |
            Q(brand__icontains=q) |
            Q(customer_name__icontains=q) |
            Q(customer_phone__icontains=q) |
            Q(customer_address__icontains=q) |
            Q(problem_description__icontains=q) |
            Q(supplier__name__icontains=q) |
            Q(note__icontains=q)
        ).select_related('supplier').distinct().order_by('-created_at')

        # ---- Dispatches ----
        dispatches = Dispatch.objects.filter(
            Q(courier_name__icontains=q) |
            Q(tracking_number__icontains=q) |
            Q(supplier__name__icontains=q) |
            Q(notes__icontains=q) |
            Q(items__warranty__invoice_number__icontains=q) |
            Q(items__warranty__serial_number__icontains=q) |
            Q(items__warranty__product_name__icontains=q) |
            Q(items__warranty__customer_name__icontains=q) |
            Q(items__warranty__customer_phone__icontains=q) |
            Q(items__old_serial_number__icontains=q) |
            Q(items__new_serial_number__icontains=q)
        ).select_related('supplier').prefetch_related('items__warranty').distinct().order_by('-created_at')

        # ---- Suppliers ----
        suppliers = Supplier.objects.filter(
            Q(name__icontains=q) |
            Q(contact_person__icontains=q) |
            Q(phone__icontains=q) |
            Q(email__icontains=q) |
            Q(address__icontains=q)
        ).order_by('name')

        # ---- Couriers ----
        couriers = Courier.objects.filter(
            Q(name__icontains=q) |
            Q(phone__icontains=q) |
            Q(email__icontains=q) |
            Q(address__icontains=q)
        ).order_by('name')

        # ---- Due: Customers ----
        due_customers = DueCustomer.objects.filter(
            Q(name__icontains=q) |
            Q(customer_id__icontains=q) |
            Q(phone__icontains=q) |
            Q(address__icontains=q)
        ).order_by('name')

        # ---- Due: Dues ----
        due_records = DueRecord.objects.filter(
            Q(customer__name__icontains=q) |
            Q(customer__customer_id__icontains=q) |
            Q(customer__phone__icontains=q) |
            Q(invoice_ref__icontains=q) |
            Q(description__icontains=q) |
            Q(remarks__icontains=q)
        ).select_related('customer').order_by('-created_at')

        # ---- Due: Payments ----
        due_payments = DuePayment.objects.filter(
            Q(customer__name__icontains=q) |
            Q(customer__customer_id__icontains=q) |
            Q(customer__phone__icontains=q) |
            Q(note__icontains=q)
        ).select_related('customer', 'due').order_by('-paid_at')

        total_results = (
            warranties.count() + dispatches.count() +
            suppliers.count() + couriers.count() +
            due_customers.count() + due_records.count() + due_payments.count()
        )

    # Attach computed values for template (so it can show due amounts/status)
    due_records_page = due_records[:50]
    for d in due_records_page:
        d.computed_paid = d.paid_amount
        d.computed_remaining = d.remaining
        d.computed_status = d.status

    context = {
        'q': q,
        'warranties': warranties[:50],
        'warranties_count': warranties.count(),
        'dispatches': dispatches[:50],
        'dispatches_count': dispatches.count(),
        'suppliers': suppliers[:50],
        'suppliers_count': suppliers.count(),
        'couriers': couriers[:50],
        'couriers_count': couriers.count(),

        # Due app
        'due_customers': due_customers[:50],
        'due_customers_count': due_customers.count(),
        'due_records': due_records_page,
        'due_records_count': due_records.count(),
        'due_payments': due_payments[:50],
        'due_payments_count': due_payments.count(),

        'total_results': total_results,
    }
    return render(request, 'warranty/global_search.html', context)