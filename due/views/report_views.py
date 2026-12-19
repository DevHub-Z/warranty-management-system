# due/views/report_views.py

import csv
from datetime import timedelta

from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Q, Sum
from django.http import HttpResponse
from django.shortcuts import render
from django.utils import timezone

from due.models import Customer, Due, DuePayment


# ============================================================
# DUE REPORT — filters + state cards + customer breakdown
# ============================================================
@login_required
def due_report(request):
    query = request.GET.get('q', '').strip()
    status = request.GET.get('status', 'all').strip()   # all / paid / partial / unpaid / overdue
    period = request.GET.get('period', 'all').strip()   # all / week / month / year
    date_from = request.GET.get('date_from', '').strip()
    date_to = request.GET.get('date_to', '').strip()

    dues = Due.objects.select_related('customer').all()

    # ── Search ──
    if query:
        dues = dues.filter(
            Q(customer__name__icontains=query) |
            Q(customer__customer_id__icontains=query) |
            Q(customer__phone__icontains=query) |
            Q(invoice_ref__icontains=query) |
            Q(description__icontains=query) |
            Q(remarks__icontains=query)
        )

    # ── Period ──
    now = timezone.now()
    if period == 'week':
        dues = dues.filter(created_at__gte=now - timedelta(days=7))
    elif period == 'month':
        dues = dues.filter(created_at__gte=now - timedelta(days=30))
    elif period == 'year':
        dues = dues.filter(created_at__gte=now - timedelta(days=365))

    # ── Custom date range (by due_date) ──
    if date_from:
        dues = dues.filter(due_date__gte=date_from)
    if date_to:
        dues = dues.filter(due_date__lte=date_to)

    # ── Status filter (python-side, since status is a property) ──
    if status in ('paid', 'partial', 'unpaid', 'overdue'):
        today = timezone.now().date()
        filtered_ids = []
        for d in dues.distinct():
            if status == 'overdue':
                if d.status != 'paid' and d.due_date and d.due_date < today:
                    filtered_ids.append(d.id)
            elif d.status == status:
                filtered_ids.append(d.id)
        dues = Due.objects.select_related('customer').filter(id__in=filtered_ids)

    dues = dues.order_by('-created_at')

    # ── State cards (all dues, not filtered) ──
    all_dues = Due.objects.all()
    total_dues_count = all_dues.count()

    total_amount = all_dues.aggregate(t=Sum('amount'))['t'] or 0
    total_paid = DuePayment.objects.aggregate(t=Sum('amount'))['t'] or 0
    total_remaining = total_amount - total_paid

    today = timezone.now().date()
    overdue_count = 0
    for d in all_dues.prefetch_related('payments'):
        if d.status != 'paid' and d.due_date and d.due_date < today:
            overdue_count += 1

    # ── Customer-wise breakdown ──
    customer_rows = []
    for c in Customer.objects.all():
        c_due = c.dues.aggregate(t=Sum('amount'))['t'] or 0
        c_paid = c.payments.aggregate(t=Sum('amount'))['t'] or 0
        c_remaining = c_due - c_paid
        if c_due > 0:
            customer_rows.append({
                'customer': c,
                'total_due': c_due,
                'total_paid': c_paid,
                'remaining': c_remaining,
                'status': 'paid' if c_remaining <= 0 else ('partial' if c_paid > 0 else 'unpaid'),
            })
    customer_rows.sort(key=lambda r: r['remaining'], reverse=True)

    # ── Pagination for customer rows ──
    paginator = Paginator(customer_rows, 10)
    page_obj = paginator.get_page(request.GET.get('page'))

    # ── Attach computed values to due rows ──
    for d in dues:
        d.computed_paid = d.paid_amount
        d.computed_remaining = d.remaining
        d.computed_status = d.status

    context = {
        'page_obj': page_obj,
        'dues': dues,
        'query': query,
        'status': status,
        'period': period,
        'date_from': date_from,
        'date_to': date_to,
        'total_dues_count': total_dues_count,
        'total_amount': total_amount,
        'total_paid': total_paid,
        'total_remaining': total_remaining,
        'overdue_count': overdue_count,
        'today': today,
    }
    return render(request, 'due/due_report.html', context)


# ============================================================
# DUE REPORT EXPORT — Excel + CSV
# ============================================================
@login_required
def due_report_export(request):
    fmt = request.GET.get('format', 'excel').lower()
    query = request.GET.get('q', '').strip()
    status = request.GET.get('status', 'all').strip()
    period = request.GET.get('period', 'all').strip()
    date_from = request.GET.get('date_from', '').strip()
    date_to = request.GET.get('date_to', '').strip()

    dues = Due.objects.select_related('customer').all()

    if query:
        dues = dues.filter(
            Q(customer__name__icontains=query) |
            Q(customer__customer_id__icontains=query) |
            Q(customer__phone__icontains=query) |
            Q(invoice_ref__icontains=query) |
            Q(description__icontains=query) |
            Q(remarks__icontains=query)
        )

    now = timezone.now()
    if period == 'week':
        dues = dues.filter(created_at__gte=now - timedelta(days=7))
    elif period == 'month':
        dues = dues.filter(created_at__gte=now - timedelta(days=30))
    elif period == 'year':
        dues = dues.filter(created_at__gte=now - timedelta(days=365))

    if date_from:
        dues = dues.filter(due_date__gte=date_from)
    if date_to:
        dues = dues.filter(due_date__lte=date_to)

    if status in ('paid', 'partial', 'unpaid', 'overdue'):
        today = timezone.now().date()
        filtered_ids = []
        for d in dues.distinct():
            if status == 'overdue':
                if d.status != 'paid' and d.due_date and d.due_date < today:
                    filtered_ids.append(d.id)
            elif d.status == status:
                filtered_ids.append(d.id)
        dues = Due.objects.select_related('customer').filter(id__in=filtered_ids)

    dues = dues.order_by('-created_at')

    headers = ['Due ID', 'Customer', 'Customer ID', 'Phone', 'Amount', 'Paid', 'Remaining', 'Status', 'Due Date', 'Expected Date', 'Created At']
    rows = []
    for d in dues:
        rows.append([
            d.id,
            d.customer.name,
            d.customer.customer_id,
            d.customer.phone,
            float(d.amount),
            float(d.paid_amount),
            float(d.remaining),
            d.status,
            d.due_date.strftime('%Y-%m-%d') if d.due_date else '',
            d.expected_date.strftime('%Y-%m-%d') if d.expected_date else '',
            d.created_at.strftime('%Y-%m-%d %H:%M'),
        ])

    if fmt == 'csv':
        response = HttpResponse(content_type='text/csv')
        response['Content-Disposition'] = 'attachment; filename="due_report.csv"'
        writer = csv.writer(response)
        writer.writerow(headers)
        for row in rows:
            writer.writerow(row)
        return response

    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side

    wb = Workbook()
    ws = wb.active
    ws.title = 'Due Report'

    header_font = Font(bold=True, color='FFFFFF', size=11)
    header_fill = PatternFill(start_color='F97316', end_color='F97316', fill_type='solid')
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
    response['Content-Disposition'] = 'attachment; filename="due_report.xlsx"'
    wb.save(response)
    return response