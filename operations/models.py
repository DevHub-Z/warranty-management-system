# operations/models.py

from django.db import models
from django.utils import timezone
from django.conf import settings


class ExpenseCategory(models.Model):
    """Expense category — e.g., Rent, Salary, Utilities."""

    name = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True, null=True)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['name']
        verbose_name = "Expense Category"
        verbose_name_plural = "Expense Categories"

    def __str__(self):
        return self.name


class Expense(models.Model):
    """Single expense entry."""

    PAYMENT_METHODS = [
        ('cash', 'Cash'),
        ('bank', 'Bank'),
        ('mobile', 'Mobile Banking'),
        ('cheque', 'Cheque'),
        ('other', 'Other'),
    ]

    # Auto ID: EXP-000001
    expense_id = models.CharField(max_length=20, unique=True, editable=False)

    category = models.ForeignKey(
        ExpenseCategory,
        on_delete=models.PROTECT,
        related_name='expenses',
    )
    title = models.CharField(max_length=200)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    payment_method = models.CharField(max_length=20, choices=PAYMENT_METHODS, default='cash')
    expense_date = models.DateField(default=timezone.now)
    note = models.TextField(blank=True, null=True)
    reference = models.CharField(max_length=100, blank=True, null=True, help_text="Invoice/voucher no.")

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True, blank=True,
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-expense_date', '-created_at']
        verbose_name = "Expense"
        verbose_name_plural = "Expenses"

    def __str__(self):
        return f"{self.expense_id} — {self.title} ({self.amount})"

    def save(self, *args, **kwargs):
        if not self.expense_id:
            last = Expense.objects.order_by('-id').first()
            next_num = (last.id + 1) if last else 1
            self.expense_id = f"EXP-{next_num:06d}"
        super().save(*args, **kwargs)


