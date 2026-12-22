from django.contrib.auth.decorators import login_required
from django.shortcuts import render
from django.http import HttpResponse, JsonResponse
from django.db.models import Sum, Count
from django.utils import timezone
from operations.models import Expense, SalaryPayment, Staff
import calendar
import csv


def _month_year(request):
    today = timezone.localdate()
    try:
        year = int(request.GET.get('year', today.year))
        month = int(request.GET.get('month', today.month))
    except (TypeError, ValueError):
        year, month = today.year, today.month
    if month < 1 or month > 12:
        month = today.month
    return year, month


def _prev_next(year, month):
    return (
        year if month > 1 else year - 1,
        month - 1 if month > 1 else 12,
        year if month < 12 else year + 1,
        month + 1 if month < 12 else 1,
    )


@login_required
def reports_home(request):
    """Reports dashboard — expense + salary summary for selected month."""
    today = timezone.localdate()          # ★ এই লাইনটি যোগ করুন
    year, month = _month_year(request)

    # ── Expense ──
    expense_qs = Expense.objects.filter(
        expense_date__year=year, expense_date__month=month
    ).select_related('category')

    expense_total = expense_qs.aggregate(s=Sum('amount'))['s'] or 0
    expense_count = expense_qs.count()

    expense_by_category = (
        expense_qs.values('category__name')
        .annotate(total=Sum('amount'), count=Count('id'))
        .order_by('-total')
    )

    expense_daily = (
        expense_qs.values('expense_date')
        .annotate(total=Sum('amount'))
        .order_by('expense_date')
    )

    # ── Salary ──
    salary_qs = SalaryPayment.objects.filter(
        year=year, month=month
    ).select_related('staff')

    salary_total = salary_qs.aggregate(s=Sum('amount'))['s'] or 0
    salary_count = salary_qs.count()

    salary_by_staff = (
        salary_qs.values('staff__name', 'staff__designation')
        .annotate(total=Sum('amount'), payments=Count('id'))
        .order_by('-total')
    )

    grand_total = expense_total + salary_total

    # ── Monthly trend (শেষ ৬ মাস) ──
    trend = []
    y, m = year, month
    for _ in range(6):
        e = Expense.objects.filter(
            expense_date__year=y, expense_date__month=m
        ).aggregate(s=Sum('amount'))['s'] or 0
        s = SalaryPayment.objects.filter(
            year=y, month=m
        ).aggregate(s=Sum('amount'))['s'] or 0
        trend.append({
            'label': f"{calendar.month_abbr[m]} {y}",
            'expense': float(e),
            'salary': float(s),
        })
        y, m = (y if m > 1 else y - 1), (m - 1 if m > 1 else 12)
    trend.reverse()

    prev_year, prev_month, next_year, next_month = _prev_next(year, month)

    context = {
        'year': year,
        'month': month,
        'month_name': calendar.month_name[month],
        'today': today,                              # ★ context-এ today পাঠানো হলো
        'prev_year': prev_year,
        'prev_month': prev_month,
        'next_year': next_year,
        'next_month': next_month,
        'month_options': [{'value': i, 'label': calendar.month_name[i]} for i in range(1, 13)],
        'year_options': list(range(today.year - 3, today.year + 2)),

        'expense_total': expense_total,
        'expense_count': expense_count,
        'expense_by_category': expense_by_category,
        'expense_daily': expense_daily,

        'salary_total': salary_total,
        'salary_count': salary_count,
        'salary_by_staff': salary_by_staff,

        'grand_total': grand_total,
        'trend': trend,
    }
    return render(request, 'operations/reports_home.html', context)


# ═══════════════════════════════════════════════════
#  EXPORT: EXPENSE (CSV / Excel)
# ═══════════════════════════════════════════════════
@login_required
def export_expense_csv(request):
    year, month = _month_year(request)
    qs = Expense.objects.filter(
        expense_date__year=year, expense_date__month=month
    ).select_related('category').order_by('expense_date')

    response = HttpResponse(content_type='text/csv')
    response['Content-Disposition'] = (
        f'attachment; filename="expense_report_{year}_{month:02d}.csv"'
    )
    writer = csv.writer(response)
    writer.writerow(['Date', 'Expense ID', 'Category', 'Title', 'Amount',
                     'Payment Method', 'Reference', 'Note'])

    for e in qs:
        writer.writerow([
            e.expense_date.strftime('%Y-%m-%d'),
            e.expense_id,
            e.category.name,
            e.title,
            e.amount,
            e.get_payment_method_display(),
            e.reference or '',
            (e.note or '').replace('\n', ' '),
        ])

    total = qs.aggregate(s=Sum('amount'))['s'] or 0
    writer.writerow([])
    writer.writerow(['', '', '', 'TOTAL', total, '', '', ''])

    return response


# ═══════════════════════════════════════════════════
#  EXPORT: SALARY (CSV / Excel)
# ═══════════════════════════════════════════════════
@login_required
def export_salary_csv(request):
    year, month = _month_year(request)
    qs = SalaryPayment.objects.filter(
        year=year, month=month
    ).select_related('staff').order_by('staff__name')

    response = HttpResponse(content_type='text/csv')
    response['Content-Disposition'] = (
        f'attachment; filename="salary_report_{year}_{month:02d}.csv"'
    )
    writer = csv.writer(response)
    writer.writerow(['Staff', 'Designation', 'Amount', 'Month', 'Year',
                     'Paid At', 'Note'])

    for s in qs:
        writer.writerow([
            s.staff.name,
            s.staff.designation or '',
            s.amount,
            s.month,
            s.year,
            s.paid_at.strftime('%Y-%m-%d %H:%M'),
            (s.note or '').replace('\n', ' '),
        ])

    total = qs.aggregate(s=Sum('amount'))['s'] or 0
    writer.writerow([])
    writer.writerow(['', '', 'TOTAL', total, '', '', ''])

    return response


# ═══════════════════════════════════════════════════
#  EXPORT: COMBINED MONTHLY SUMMARY (CSV)
# ═══════════════════════════════════════════════════
@login_required
def export_summary_csv(request):
    year, month = _month_year(request)

    expense_total = Expense.objects.filter(
        expense_date__year=year, expense_date__month=month
    ).aggregate(s=Sum('amount'))['s'] or 0

    salary_total = SalaryPayment.objects.filter(
        year=year, month=month
    ).aggregate(s=Sum('amount'))['s'] or 0

    response = HttpResponse(content_type='text/csv')
    response['Content-Disposition'] = (
        f'attachment; filename="monthly_summary_{year}_{month:02d}.csv"'
    )
    writer = csv.writer(response)
    writer.writerow(['Monthly Summary', f'{calendar.month_name[month]} {year}'])
    writer.writerow([])
    writer.writerow(['Item', 'Amount'])
    writer.writerow(['Total Expense', expense_total])
    writer.writerow(['Total Salary', salary_total])
    writer.writerow(['Grand Total', expense_total + salary_total])

    writer.writerow([])
    writer.writerow(['Expense by Category'])
    writer.writerow(['Category', 'Amount'])
    for row in (Expense.objects.filter(
            expense_date__year=year, expense_date__month=month
        ).values('category__name').annotate(total=Sum('amount')).order_by('-total')):
        writer.writerow([row['category__name'], row['total']])

    writer.writerow([])
    writer.writerow(['Salary by Staff'])
    writer.writerow(['Staff', 'Amount'])
    for row in (SalaryPayment.objects.filter(
            year=year, month=month
        ).values('staff__name').annotate(total=Sum('amount')).order_by('-total')):
        writer.writerow([row['staff__name'], row['total']])

    return response