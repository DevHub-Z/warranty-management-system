# operations/admin.py

from django.contrib import admin
from .models import Expense, ExpenseCategory


@admin.register(ExpenseCategory)
class ExpenseCategoryAdmin(admin.ModelAdmin):
    list_display = ('name', 'created_at')
    search_fields = ('name',)


@admin.register(Expense)
class ExpenseAdmin(admin.ModelAdmin):
    list_display = ('expense_id', 'title', 'category', 'amount', 'expense_date', 'payment_method')
    list_filter = ('category', 'payment_method', 'expense_date')
    search_fields = ('expense_id', 'title', 'reference')
    readonly_fields = ('expense_id', 'created_at', 'updated_at')