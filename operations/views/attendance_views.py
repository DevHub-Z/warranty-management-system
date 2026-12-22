from django.contrib.auth.decorators import login_required
from django.shortcuts import render, redirect
from django.utils import timezone
from django.contrib import messages
from django.http import JsonResponse
from operations.models import Attendance, Staff
from datetime import timedelta
import calendar


@login_required
def attendance_list(request):
    today = timezone.localdate()
    year = int(request.GET.get('year', today.year))
    month = int(request.GET.get('month', today.month))

    # ── AJAX POST ──
    if request.method == 'POST':
        staff_id = request.POST.get('staff_id')
        status = request.POST.get('status')
        att_date = request.POST.get('date') or today.isoformat()

        if not staff_id or not status:
            return JsonResponse({'ok': False, 'error': 'Missing fields'}, status=400)

        try:
            staff = Staff.objects.get(pk=staff_id)
            obj, created = Attendance.objects.update_or_create(
                staff=staff, date=att_date,
                defaults={'status': status},
            )
            return JsonResponse({
                'ok': True, 'staff_id': staff.id, 'status': status,
                'label': obj.get_status_display(), 'date': att_date,
            })
        except Staff.DoesNotExist:
            return JsonResponse({'ok': False, 'error': 'Staff not found'}, status=404)

    # ── GET ──
    staff_list = Staff.objects.filter(is_active=True).order_by('name')
    first_day, num_days = calendar.monthrange(year, month)
    days = list(range(1, num_days + 1))

    records = Attendance.objects.filter(
        date__year=year, date__month=month
    ).select_related('staff')

    att_map = {}
    today_map = {}
    for r in records:
        att_map.setdefault(r.staff_id, {})[r.date.day] = r.status
        if r.date == today:
            today_map[r.staff_id] = r.status

    # ★ Summary গণনা: P / L / A / W / % ★
    calendar_rows = []
    for staff in staff_list:
        row = {'staff': staff, 'days': [], 'summary': {'p': 0, 'l': 0, 'a': 0, 'w': 0, 'pct': 0}}
        counts = {'present': 0, 'leave': 0, 'absent': 0, 'weekend': 0}
        for d in days:
            status = att_map.get(staff.id, {}).get(d, '')
            row['days'].append({'day': d, 'status': status})
            if status in counts:
                counts[status] += 1

        row['summary']['p'] = counts['present']
        row['summary']['l'] = counts['leave']
        row['summary']['a'] = counts['absent']
        row['summary']['w'] = counts['weekend']

        # % = Present ÷ (Total days − Weekend) × 100
        working_days = num_days - counts['weekend']
        row['summary']['pct'] = (
            round(counts['present'] / working_days * 100) if working_days > 0 else 0
        )
        calendar_rows.append(row)

    # প্রতিটি staff-এর আজকের স্ট্যাটাস
    staff_today_status = [
        {'staff': s, 'today_status': today_map.get(s.id, 'present')}
        for s in staff_list
    ]

    # ★ Date dropdown options: শেষ ৩০ দিন + আগামী ৭ দিন ★
    date_options = [today + timedelta(days=i) for i in range(-30, 8)]

    # ★ Month dropdown options ★
    month_options = [
        {'value': m, 'label': calendar.month_name[m]}
        for m in range(1, 13)
    ]

    context = {
        'staff_list': staff_list,
        'staff_today_status': staff_today_status,
        'calendar_rows': calendar_rows,
        'days': days,
        'year': year,
        'month': month,
        'month_name': calendar.month_name[month],
        'today': today,
        'status_choices': Attendance.STATUS_CHOICES,
        'prev_year': year if month > 1 else year - 1,
        'prev_month': month - 1 if month > 1 else 12,
        'next_year': year if month < 12 else year + 1,
        'next_month': month + 1 if month < 12 else 1,
        'date_options': date_options,      # ★ নতুন
        'month_options': month_options,    # ★ নতুন
    }
    return render(request, 'operations/attendance_list.html', context)