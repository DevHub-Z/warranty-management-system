# operations/views/expenses_views.py

import csv
from datetime import timedelta
from calendar import monthrange

from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Q, Sum
from django.db import IntegrityError
from django.http import JsonResponse, HttpResponse
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_POST
from django.utils import timezone

from operations.models import Expense, ExpenseCategory


# ============================================================
# EXPENSE LIST — inline form + category table + category cost
# ============================================================
@login_required
def expenses_list(request):
    query = request.GET.get('q', '').strip()
    month_filter = request.GET.get('month', '').strip()   # 'YYYY-MM'

    expenses = Expense.objects.select_related('category').all()

    # Search
    if query:
        expenses = expenses.filter(
            Q(expense_id__icontains=query) |
            Q(title__icontains=query) |
            Q(note__icontains=query) |
            Q(category__name__icontains=query)
        )

    # ✅ Month filter
    selected_month_label = 'All Time'
    if month_filter:
        try:
            year, month = map(int, month_filter.split('-'))
            start = timezone.datetime(year, month, 1).date()
            last_day = monthrange(year, month)[1]
            end = timezone.datetime(year, month, last_day).date()
            expenses = expenses.filter(expense_date__gte=start, expense_date__lte=end)
            selected_month_label = start.strftime('%B %Y')
        except (ValueError, IndexError):
            pass

    expenses = expenses.order_by('-expense_date', '-created_at')

    # ── State cards (all expenses) ──
    all_expenses = Expense.objects.all()
    total_expenses = all_expenses.count()
    total_amount = all_expenses.aggregate(t=Sum('amount'))['t'] or 0

    today = timezone.now().date()
    today_amount = all_expenses.filter(expense_date=today).aggregate(t=Sum('amount'))['t'] or 0

    month_start = today.replace(day=1)
    last_day = monthrange(today.year, today.month)[1]
    month_end = today.replace(day=last_day)
    this_month_amount = all_expenses.filter(
        expense_date__gte=month_start, expense_date__lte=month_end
    ).aggregate(t=Sum('amount'))['t'] or 0

    # ✅ Category-wise cost — filtered period (dynamic — only categories with amount > 0)
    category_totals = []
    for cat in ExpenseCategory.objects.all().order_by('name'):
        total = expenses.filter(category=cat).aggregate(t=Sum('amount'))['t'] or 0
        if total > 0:
            category_totals.append({
                'id': cat.pk,
                'name': cat.name,
                'total': float(total),
                'count': expenses.filter(category=cat).count(),
            })
    category_totals.sort(key=lambda x: -x['total'])

    # Total of filtered expenses
    filtered_total = expenses.aggregate(t=Sum('amount'))['t'] or 0

    # Categories (for dropdown)
    categories = ExpenseCategory.objects.all().order_by('name')

    # Month options — unique months from existing expenses
    months_qs = Expense.objects.dates('expense_date', 'month', order='DESC')
    month_options = []
    for m in months_qs:
        month_options.append({
            'value': m.strftime('%Y-%m'),
            'label': m.strftime('%B %Y'),
        })

    # Pagination
    paginator = Paginator(expenses, 10)
    page_obj = paginator.get_page(request.GET.get('page'))

    context = {
        'page_obj': page_obj,
        'query': query,
        'month_filter': month_filter,
        'selected_month_label': selected_month_label,
        'categories': categories,
        'month_options': month_options,
        'total_expenses': total_expenses,
        'total_amount': total_amount,
        'today_amount': today_amount,
        'month_amount': this_month_amount,
        'filtered_total': filtered_total,
        'category_totals': category_totals,
    }
    return render(request, 'operations/expenses_list.html', context)


# ============================================================
# ADD EXPENSE — AJAX
# ============================================================
@login_required
@require_POST
def expense_add(request):
    amount_raw = (request.POST.get('amount') or '').strip()
    category_id = (request.POST.get('category') or '').strip()
    expense_date = (request.POST.get('expense_date') or '').strip()
    note = (request.POST.get('note') or '').strip()

    if not amount_raw:
        return JsonResponse({'success': False, 'error': 'Amount is required.'})
    try:
        amount = float(amount_raw)
        if amount <= 0:
            return JsonResponse({'success': False, 'error': 'Amount must be greater than 0.'})
    except ValueError:
        return JsonResponse({'success': False, 'error': 'Invalid amount.'})

    if not category_id:
        return JsonResponse({'success': False, 'error': 'Category is required.'})

    category = ExpenseCategory.objects.filter(pk=category_id).first()
    if not category:
        return JsonResponse({'success': False, 'error': 'Invalid category.'})

    try:
        expense = Expense.objects.create(
            title=category.name,
            amount=amount,
            category=category,
            payment_method='cash',
            expense_date=expense_date or timezone.now().date(),
            note=note or None,
            created_by=request.user,
        )
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)})

    return JsonResponse({
        'success': True,
        'message': f"Expense added: {category.name} — ৳{amount:.2f}",
        'expense': {
            'id': expense.pk,
            'expense_id': expense.expense_id,
            'category': category.name,
            'amount': float(expense.amount),
        },
    })


# ============================================================
# EDIT EXPENSE — AJAX
# ============================================================
@login_required
@require_POST
def expense_edit(request, pk):
    expense = get_object_or_404(Expense, pk=pk)

    amount_raw = (request.POST.get('amount') or '').strip()
    category_id = (request.POST.get('category') or '').strip()
    expense_date = (request.POST.get('expense_date') or '').strip()
    note = (request.POST.get('note') or '').strip()

    if not amount_raw:
        return JsonResponse({'success': False, 'error': 'Amount is required.'})
    try:
        amount = float(amount_raw)
        if amount <= 0:
            return JsonResponse({'success': False, 'error': 'Amount must be greater than 0.'})
    except ValueError:
        return JsonResponse({'success': False, 'error': 'Invalid amount.'})

    if not category_id:
        return JsonResponse({'success': False, 'error': 'Category is required.'})

    category = ExpenseCategory.objects.filter(pk=category_id).first()
    if not category:
        return JsonResponse({'success': False, 'error': 'Invalid category.'})

    expense.title = category.name
    expense.amount = amount
    expense.category = category
    if expense_date:
        expense.expense_date = expense_date
    expense.note = note or None
    expense.save()

    return JsonResponse({
        'success': True,
        'message': f"Expense updated.",
    })


# ============================================================
# DELETE EXPENSE — AJAX
# ============================================================
@login_required
@require_POST
def expense_delete(request, pk):
    expense = get_object_or_404(Expense, pk=pk)
    title = expense.title

    try:
        expense.delete()
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)}, status=400)

    return JsonResponse({
        'success': True,
        'message': f"Expense '{title}' deleted.",
    })


# ============================================================
# EXPENSE DETAIL — JSON
# ============================================================
@login_required
def expense_detail(request, pk):
    expense = get_object_or_404(Expense, pk=pk)
    return JsonResponse({
        'success': True,
        'expense': {
            'id': expense.pk,
            'expense_id': expense.expense_id,
            'amount': float(expense.amount),
            'category': expense.category.name if expense.category else '',
            'category_id': expense.category_id,
            'expense_date': expense.expense_date.strftime('%d %b %Y'),
            'expense_date_raw': expense.expense_date.strftime('%Y-%m-%d'),
            'note': expense.note or '',
            'created_by': expense.created_by.username if expense.created_by else '—',
            'created_at': expense.created_at.strftime('%d %b %Y, %I:%M %p'),
        },
    })


# ============================================================
# CATEGORY QUICK ADD — AJAX
# ============================================================
@login_required
@require_POST
def category_add(request):
    name = (request.POST.get('name') or '').strip()
    if not name:
        return JsonResponse({'success': False, 'error': 'Category name is required.'})

    if ExpenseCategory.objects.filter(name__iexact=name).exists():
        return JsonResponse({'success': False, 'error': 'Category already exists.'})

    try:
        cat = ExpenseCategory.objects.create(name=name)
    except IntegrityError:
        return JsonResponse({'success': False, 'error': 'Category already exists.'})
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)})

    return JsonResponse({
        'success': True,
        'message': f"Category '{cat.name}' added.",
        'category': {'id': cat.pk, 'name': cat.name},
    })


# ============================================================
# EXPENSE EXPORT — Excel + CSV
# ============================================================
@login_required
def expense_export(request):
    fmt = request.GET.get('format', 'excel').lower()
    query = request.GET.get('q', '').strip()
    month_filter = request.GET.get('month', '').strip()

    expenses = Expense.objects.select_related('category').all()

    if query:
        expenses = expenses.filter(
            Q(expense_id__icontains=query) |
            Q(title__icontains=query) |
            Q(note__icontains=query) |
            Q(category__name__icontains=query)
        )

    if month_filter:
        try:
            year, month = map(int, month_filter.split('-'))
            start = timezone.datetime(year, month, 1).date()
            last_day = monthrange(year, month)[1]
            end = timezone.datetime(year, month, last_day).date()
            expenses = expenses.filter(expense_date__gte=start, expense_date__lte=end)
        except (ValueError, IndexError):
            pass

    expenses = expenses.order_by('-expense_date', '-created_at')

    headers = ['Expense ID', 'Date', 'Category', 'Amount', 'Note']
    rows = []
    for e in expenses:
        rows.append([
            e.expense_id,
            e.expense_date.strftime('%Y-%m-%d'),
            e.category.name if e.category else '',
            float(e.amount),
            e.note or '',
        ])

    if fmt == 'csv':
        response = HttpResponse(content_type='text/csv')
        response['Content-Disposition'] = 'attachment; filename="expenses.csv"'
        writer = csv.writer(response)
        writer.writerow(headers)
        for row in rows:
            writer.writerow(row)
        return response

    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side

    wb = Workbook()
    ws = wb.active
    ws.title = 'Expenses'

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
    response['Content-Disposition'] = 'attachment; filename="expenses.xlsx"'
    wb.save(response)
    return response