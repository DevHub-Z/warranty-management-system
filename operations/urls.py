from django.urls import path
from .views import expenses_views, attendance_views, salary_views, reports_views

app_name = 'operations'

urlpatterns = [
    # Expense
    path('expenses/', expenses_views.expenses_list, name='expenses_list'),
    path('expenses/add/', expenses_views.expense_add, name='expense_add'),
    path('expenses/<int:pk>/edit/', expenses_views.expense_edit, name='expense_edit'),
    path('expenses/<int:pk>/delete/', expenses_views.expense_delete, name='expense_delete'),
    path('expenses/<int:pk>/detail/', expenses_views.expense_detail, name='expense_detail'),
    path('expenses/export/', expenses_views.expense_export, name='expense_export'),
    path('categories/add/', expenses_views.category_add, name='category_add'),

    # Attendance
    path('attendance/', attendance_views.attendance_list, name='attendance_list'),

    # Salary
    path('salary/', salary_views.salary_list, name='salary_list'),

    # ★ Reports ★
    path('reports/', reports_views.reports_home, name='reports_home'),
    path('reports/export/expense/', reports_views.export_expense_csv, name='export_expense_csv'),
    path('reports/export/salary/', reports_views.export_salary_csv, name='export_salary_csv'),
    path('reports/export/summary/', reports_views.export_summary_csv, name='export_summary_csv'),
]