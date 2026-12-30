# due/forms.py

from decimal import Decimal

from django import forms
from django.core.exceptions import ValidationError
from django.db.models import Sum

from due.models import Customer, Due, DuePayment, DueItem


FIELD_CLS = (
    'w-full px-3 py-2 border border-slate-300 rounded-lg '
    'focus:outline-none focus:ring-2 focus:ring-orange-500 focus:border-orange-500 '
    'dark:bg-slate-800 dark:border-slate-700 dark:text-white'
)


class DueAdminForm(forms.ModelForm):
    class Meta:
        model = Due
        fields = '__all__'
        widgets = {
            # customer — autocomplete_fields থেকে আসবে, override করবেন না
            'amount': forms.NumberInput(attrs={'class': FIELD_CLS, 'step': '0.01', 'min': '0'}),
            'invoice_ref': forms.TextInput(attrs={'class': FIELD_CLS}),
            'description': forms.Textarea(attrs={'class': FIELD_CLS, 'rows': 3}),
            'due_date': forms.DateInput(attrs={'class': FIELD_CLS, 'type': 'date'}),
            'expected_date': forms.DateInput(attrs={'class': FIELD_CLS, 'type': 'date'}),
            'remarks': forms.Textarea(attrs={'class': FIELD_CLS, 'rows': 2}),
        }

    def clean_amount(self):
        amount = self.cleaned_data.get('amount')
        if amount is None:
            raise ValidationError('Amount is required.')
        if amount <= 0:
            raise ValidationError('Amount must be greater than 0.')
        return amount

    def clean(self):
        cleaned = super().clean()
        amount = cleaned.get('amount')
        instance = self.instance

        if instance and instance.pk and amount is not None:
            try:
                paid = instance.paid_amount
            except Exception:
                paid = Decimal('0')
            if amount < paid:
                raise ValidationError(
                    f'Amount ({amount}) cannot be less than already paid ({paid}). '
                    f'Delete or adjust payments first.'
                )
        return cleaned


class DuePaymentAdminForm(forms.ModelForm):
    class Meta:
        model = DuePayment
        fields = '__all__'
        widgets = {
            # customer, due — autocomplete_fields থেকে আসবে
            'amount': forms.NumberInput(attrs={'class': FIELD_CLS, 'step': '0.01', 'min': '0'}),
            'payment_method': forms.Select(attrs={'class': FIELD_CLS}),
            'note': forms.Textarea(attrs={'class': FIELD_CLS, 'rows': 2}),
            'paid_at': forms.DateTimeInput(attrs={'class': FIELD_CLS, 'type': 'datetime-local'}),
        }

    def clean_amount(self):
        amount = self.cleaned_data.get('amount')
        if amount is None:
            raise ValidationError('Amount is required.')
        if amount <= 0:
            raise ValidationError('Amount must be greater than 0.')
        return amount

    def clean(self):
        cleaned = super().clean()
        customer = cleaned.get('customer')
        due = cleaned.get('due')
        amount = cleaned.get('amount')
        instance = self.instance

        if due and customer and due.customer_id != customer.id:
            raise ValidationError(
                f"The selected Due (#{due.id}) belongs to a different customer "
                f"({due.customer.name}). Please pick a due for {customer.name}, "
                f"or change the customer."
            )

        if due and amount is not None:
            other_paid = due.payments.exclude(pk=instance.pk).aggregate(
                t=Sum('amount')
            )['t'] or Decimal('0')
            remaining = due.amount - other_paid
            if amount > remaining:
                raise ValidationError(
                    f"Payment amount ({amount}) exceeds remaining due ({remaining}) "
                    f"for Due #{due.id}. You can pay at most {remaining}."
                )
        return cleaned


class DueItemAdminForm(forms.ModelForm):
    class Meta:
        model = DueItem
        fields = '__all__'
        widgets = {
            'product_name': forms.TextInput(attrs={'class': FIELD_CLS}),
            'qty': forms.NumberInput(attrs={'class': FIELD_CLS, 'step': '0.01', 'min': '0'}),
            'price': forms.NumberInput(attrs={'class': FIELD_CLS, 'step': '0.01', 'min': '0'}),
        }

    def save(self, commit=True):
        instance = super().save(commit=False)
        instance.total = (instance.qty or Decimal('0')) * (instance.price or Decimal('0'))
        if commit:
            instance.save()
        return instance


class CustomerAdminForm(forms.ModelForm):
    class Meta:
        model = Customer
        fields = '__all__'
        widgets = {
            'customer_id': forms.TextInput(attrs={'class': FIELD_CLS, 'readonly': 'readonly'}),
            'name': forms.TextInput(attrs={'class': FIELD_CLS}),
            'phone': forms.TextInput(attrs={'class': FIELD_CLS}),
            'address': forms.Textarea(attrs={'class': FIELD_CLS, 'rows': 2}),
        }

    def clean_phone(self):
        phone = (self.cleaned_data.get('phone') or '').strip()
        if not phone:
            raise ValidationError('Phone is required.')
        qs = Customer.objects.filter(phone=phone)
        if self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise ValidationError('This phone number already exists for another customer.')
        return phone