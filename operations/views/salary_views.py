from django.contrib.auth.decorators import login_required
from django.shortcuts import render
from django.utils import timezone
from django.http import JsonResponse
from django.db.models import Sum
from operations.models import Staff, SalaryPayment
from decimal import Decimal, InvalidOperation
import calendar


@login_required
def salary_list(request):
    today = timezone.localdate()
    year = int(request.GET.get('year', today.year))
    month = int(request.GET.get('month', today.month))
    staff_filter = request.GET.get('staff', '')

    # ── AJAX POST ──
    if request.method == 'POST':
        action = request.POST.get('action')

        # ১. Staff যোগ
        if action == 'add_staff':
            name = (request.POST.get('name') or '').strip()
            phone = (request.POST.get('phone') or '').strip()
            designation = (request.POST.get('designation') or '').strip()
            salary_raw = request.POST.get('salary') or '0'
            if not name:
                return JsonResponse({'ok': False, 'error': 'Staff name required'}, status=400)
            try:
                salary = Decimal(salary_raw)
            except InvalidOperation:
                return JsonResponse({'ok': False, 'error': 'Invalid salary'}, status=400)
            staff = Staff.objects.create(
                name=name, phone=phone or None, designation=designation or None,
                salary=salary, is_active=True,
            )
            return JsonResponse({'ok': True, 'staff': {
                'id': staff.id, 'name': staff.name,
                'phone': staff.phone or '', 'designation': staff.designation or '',
                'salary': str(staff.salary),
            }})

        # ২. Salary pay (partial payment — unique নেই, প্রতিবার নতুন রেকর্ড)
        if action == 'pay_salary':
            staff_id = request.POST.get('staff_id')
            amount_raw = request.POST.get('amount') or '0'
            pay_month = request.POST.get('month') or str(today.month)
            pay_year = request.POST.get('year') or str(today.year)
            note = (request.POST.get('note') or '').strip()
            if not staff_id:
                return JsonResponse({'ok': False, 'error': 'Staff required'}, status=400)
            try:
                staff = Staff.objects.get(pk=staff_id)
            except Staff.DoesNotExist:
                return JsonResponse({'ok': False, 'error': 'Staff not found'}, status=404)
            try:
                amount = Decimal(amount_raw)
            except InvalidOperation:
                return JsonResponse({'ok': False, 'error': 'Invalid amount'}, status=400)
            if amount <= 0:
                return JsonResponse({'ok': False, 'error': 'Amount must be positive'}, status=400)

            payment = SalaryPayment.objects.create(
                staff=staff, month=int(pay_month), year=int(pay_year),
                amount=amount, note=note or None,
            )
            return JsonResponse({'ok': True, 'payment': {
                'id': payment.id, 'staff_id': staff.id, 'staff_name': staff.name,
                'amount': str(payment.amount), 'month': payment.month,
                'year': payment.year, 'note': payment.note or '',
            }})

        # ৩. Staff এডিট
        if action == 'edit_staff':
            staff_id = request.POST.get('staff_id')
            try:
                staff = Staff.objects.get(pk=staff_id)
            except Staff.DoesNotExist:
                return JsonResponse({'ok': False, 'error': 'Staff not found'}, status=404)
            staff.name = (request.POST.get('name') or staff.name).strip()
            staff.phone = (request.POST.get('phone') or '').strip() or None
            staff.designation = (request.POST.get('designation') or '').strip() or None
            try:
                staff.salary = Decimal(request.POST.get('salary') or staff.salary)
            except InvalidOperation:
                return JsonResponse({'ok': False, 'error': 'Invalid salary'}, status=400)
            staff.save()
            return JsonResponse({'ok': True, 'staff': {
                'id': staff.id, 'name': staff.name,
                'phone': staff.phone or '', 'designation': staff.designation or '',
                'salary': str(staff.salary),
            }})

        # ৪. Staff ডিলিট
        if action == 'delete_staff':
            staff_id = request.POST.get('staff_id')
            try:
                staff = Staff.objects.get(pk=staff_id)
            except Staff.DoesNotExist:
                return JsonResponse({'ok': False, 'error': 'Staff not found'}, status=404)
            staff.delete()
            return JsonResponse({'ok': True})

        # ৫. Payment ডিলিট (partial payment ভুল হলে)
        if action == 'delete_payment':
            pay_id = request.POST.get('payment_id')
            try:
                SalaryPayment.objects.get(pk=pay_id).delete()
            except SalaryPayment.DoesNotExist:
                return JsonResponse({'ok': False, 'error': 'Payment not found'}, status=404)
            return JsonResponse({'ok': True})

        return JsonResponse({'ok': False, 'error': 'Unknown action'}, status=400)

    # ── GET ──
    staff_list = Staff.objects.filter(is_active=True).order_by('name')

    # এই মাসের সব পেমেন্ট
    month_payments = SalaryPayment.objects.filter(
        month=month, year=year
    ).select_related('staff')

    # staff_id -> month total
    paid_this_month_map = {}
    for p in month_payments:
        paid_this_month_map[p.staff_id] = paid_this_month_map.get(p.staff_id, Decimal('0')) + p.amount

    # প্রতিটি staff-এর overall paid, due/over
    staff_rows = []
    total_salary_all = Decimal('0')
    total_paid_all = Decimal('0')
    total_due_all = Decimal('0')
    total_over_all = Decimal('0')

    for s in staff_list:
        paid_total = s.salary_payments.aggregate(t=Sum('amount'))['t'] or Decimal('0')
        diff = s.salary - paid_total  # positive = due, negative = over
        due = diff if diff > 0 else Decimal('0')
        over = (-diff) if diff < 0 else Decimal('0')
        paid_this_month = paid_this_month_map.get(s.id, Decimal('0'))

        total_salary_all += s.salary
        total_paid_all += paid_total
        total_due_all += due
        total_over_all += over

        staff_rows.append({
            'staff': s,
            'paid_total': paid_total,
            'due': due,
            'over': over,
            'paid_this_month': paid_this_month,
            'month_diff': s.salary - paid_this_month,  # এই মাসে বাকি/over
        })

    # নিচের রিপোর্ট টেবিলের জন্য ফিল্টার
    payments_qs = SalaryPayment.objects.select_related('staff').filter(
        month=month, year=year
    ).order_by('-paid_at')
    if staff_filter:
        payments_qs = payments_qs.filter(staff_id=staff_filter)

    month_paid_total = month_payments.aggregate(t=Sum('amount'))['t'] or Decimal('0')

    # staff별 মাসিক রিপোর্ট সারাংশ (dropdown-এ staff সিলেক্ট করলে বা সব দেখাতে)
    report_rows = []
    for s in staff_list:
        if staff_filter and str(s.id) != str(staff_filter):
            continue
        month_paid = paid_this_month_map.get(s.id, Decimal('0'))
        diff = s.salary - month_paid
        report_rows.append({
            'staff': s,
            'salary': s.salary,
            'paid': month_paid,
            'due': diff if diff > 0 else Decimal('0'),
            'over': (-diff) if diff < 0 else Decimal('0'),
        })

    month_name = calendar.month_name[month]

    context = {
        'staff_list': staff_list,
        'staff_rows': staff_rows,
        'payments': payments_qs,
        'report_rows': report_rows,
        'total_salary_all': total_salary_all,
        'total_paid_all': total_paid_all,
        'total_due_all': total_due_all,
        'total_over_all': total_over_all,
        'month_paid_total': month_paid_total,
        'year': year,
        'month': month,
        'month_name': month_name,
        'today': today,
        'staff_filter': staff_filter,
        'month_choices': [(i, calendar.month_name[i]) for i in range(1, 13)],
    }
    return render(request, 'operations/salary_list.html', context)