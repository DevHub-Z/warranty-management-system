# operations/models.py

from django.db import models
from django.utils import timezone
from django.conf import settings
# models.py-এর উপরে
 # অ্যাপের নাম আপনার প্রকল্প অনুযায়ী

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

class Staff(models.Model):
    """Staff member — used by Attendance and SalaryPayment."""

    name = models.CharField(max_length=150)
    phone = models.CharField(max_length=20, blank=True, null=True)
    designation = models.CharField(max_length=100, blank=True, null=True)
    salary = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    is_active = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['name']
        verbose_name = "Staff"
        verbose_name_plural = "Staff"

    def __str__(self):
        return self.name


class Attendance(models.Model):
    STATUS_CHOICES = [
        ('present', 'Present'),
        ('absent', 'Absent'),
        ('leave', 'Leave'),
        ('weekend', 'Weekend'),
    ]

    staff = models.ForeignKey(Staff, on_delete=models.CASCADE, related_name='attendances')  # আপনার বিদ্যমান FK নাম অনুযায়ী
    date = models.DateField(default=timezone.localdate)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='present')
    note = models.TextField(blank=True, null=True)

    class Meta:
        ordering = ['-date']
        constraints = [
            models.UniqueConstraint(fields=['staff', 'date'], name='unique_staff_attendance_date')
        ]


class SalaryPayment(models.Model):
    """Salary payment — partial payment allowed, multiple per month."""

    staff = models.ForeignKey(
        Staff, on_delete=models.CASCADE, related_name='salary_payments',
    )
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    month = models.PositiveSmallIntegerField()
    year = models.PositiveSmallIntegerField()
    note = models.TextField(blank=True, null=True)
    paid_at = models.DateTimeField(default=timezone.now)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-year', '-month', '-paid_at']
        verbose_name = "Salary Payment"
        verbose_name_plural = "Salary Payments"
        # unique_together সরানো হয়েছে — একই মাসে একাধিক partial payment 허용

    def __str__(self):
        return f"{self.staff.name} — {self.month}/{self.year} — {self.amount}"

    
