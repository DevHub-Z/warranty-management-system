# due/models.py

from decimal import Decimal

from django.db import models, transaction
from django.utils import timezone


# ═══════════════════════════════════════════════════════════
# CUSTOMER
# ═══════════════════════════════════════════════════════════
class Customer(models.Model):
    customer_id = models.CharField(max_length=20, unique=True, editable=False)
    name = models.CharField(max_length=150)
    phone = models.CharField(max_length=20, unique=True)
    address = models.TextField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    # ── ID generation (FIXED) ────────────────────────────────
    def save(self, *args, **kwargs):
        if not self.customer_id:
            self.customer_id = self._generate_customer_id()
        super().save(*args, **kwargs)

    @classmethod
    def _generate_customer_id(cls):
        """Generate next CUS-NNNNNN safely.

        - Uses MAX(id) under a row lock, not COUNT() / bare ORDER BY.
        - Skips any code already taken (handles gaps after deletes).
        - Atomic so two concurrent inserts serialize here.
        """
        with transaction.atomic():
            last = cls.objects.select_for_update().order_by('-id').first()
            next_num = (last.id if last else 0) + 1
            candidate = f'CUS-{next_num:06d}'
            while cls.objects.filter(customer_id=candidate).exists():
                next_num += 1
                candidate = f'CUS-{next_num:06d}'
            return candidate

    def __str__(self):
        return f"{self.customer_id} - {self.name}"

    @property
    def total_due(self):
        """Total due = sum of due amounts - sum of payments.

        Kept as a property for template compatibility. For list pages,
        prefer the annotated `_due` value from the view — it avoids
        one extra query per row.
        """
        total_due = self.dues.aggregate(t=models.Sum('amount'))['t'] or Decimal('0')
        total_paid = self.payments.aggregate(t=models.Sum('amount'))['t'] or Decimal('0')
        return total_due - total_paid

    @property
    def total_paid(self):
        return self.payments.aggregate(t=models.Sum('amount'))['t'] or Decimal('0')


# ═══════════════════════════════════════════════════════════
# DUE (Receivable — customer er kache taka paoa)
# ═══════════════════════════════════════════════════════════
class Due(models.Model):
    customer = models.ForeignKey(
        Customer, on_delete=models.PROTECT, related_name='dues'
    )
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    invoice_ref = models.CharField(max_length=50, blank=True, null=True)
    description = models.TextField(blank=True, null=True)
    due_date = models.DateField(blank=True, null=True)
    expected_date = models.DateField(blank=True, null=True)
    remarks = models.TextField(blank=True, null=True)

    # due/models.py — Due model-এ যোগ করুন
    firebase_id = models.CharField(max_length=128, unique=True, null=True, blank=True)
    firebase_created_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"Due #{self.id} - {self.customer.name} - {self.amount}"

    @property
    def paid_amount(self):
        return self.payments.aggregate(t=models.Sum('amount'))['t'] or Decimal('0')

    @property
    def remaining(self):
        return self.amount - self.paid_amount

    @property
    def status(self):
        paid = self.paid_amount
        if paid >= self.amount:
            return 'paid'
        elif paid > 0:
            return 'partial'
        return 'unpaid'


# ═══════════════════════════════════════════════════════════
# DUE PAYMENT (Collection — customer payment)
# ═══════════════════════════════════════════════════════════
class DuePayment(models.Model):
    PAYMENT_METHODS = [
        ('cash', 'Cash'),
        ('bkash', 'bKash'),
        ('nagad', 'Nagad'),
        ('bank', 'Bank'),
        ('other', 'Other'),
    ]

    customer = models.ForeignKey(
        Customer, on_delete=models.PROTECT, related_name='payments'
    )
    due = models.ForeignKey(
        Due, on_delete=models.SET_NULL, blank=True, null=True, related_name='payments'
    )
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    payment_method = models.CharField(max_length=20, choices=PAYMENT_METHODS, default='cash')
    note = models.TextField(blank=True, null=True)
    paid_at = models.DateTimeField(default=timezone.now)

    firebase_id = models.CharField(max_length=128, unique=True, null=True, blank=True)

    
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-paid_at']

    def __str__(self):
        return f"Payment #{self.id} - {self.customer.name} - {self.amount}"


# ═══════════════════════════════════════════════════════════
# DUE ITEM (Product line item — Due Entry page er products)
# ═══════════════════════════════════════════════════════════
class DueItem(models.Model):
    due = models.ForeignKey(Due, on_delete=models.CASCADE, related_name='items')
    product_name = models.CharField(max_length=200)
    qty = models.DecimalField(max_digits=10, decimal_places=2, default=1)
    price = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    total = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['id']

    def save(self, *args, **kwargs):
        self.total = self.qty * self.price
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.product_name} x {self.qty}"