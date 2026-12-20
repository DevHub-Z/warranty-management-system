# operations/urls.py

from django.urls import path
from .views import expenses_views


app_name = 'operations'

urlpatterns = [
    # Expense
    path('expenses/', expenses_views.expenses_list, name='expenses_list'),
    path('expenses/add/', expenses_views.expense_add, name='expense_add'),
    path('expenses/<int:pk>/edit/', expenses_views.expense_edit, name='expense_edit'),
    path('expenses/<int:pk>/delete/', expenses_views.expense_delete, name='expense_delete'),
    path('expenses/<int:pk>/detail/', expenses_views.expense_detail, name='expense_detail'),
    path('expenses/export/', expenses_views.expense_export, name='expense_export'),

    # Category quick-add
    path('categories/add/', expenses_views.category_add, name='category_add'),


    # Attendance routes
   # path('attendance/', attendance_views.attendance_list, name='attendance_list'),
    

    # Staff (all AJAX except list)
    #path('staff/', salary_views.staff_list, name='staff_list'),
]


    
