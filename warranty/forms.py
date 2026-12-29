# warranty/forms.py

from django import forms
from django.core.validators import RegexValidator
from django.forms import inlineformset_factory
from django.utils import timezone

from .models import (
    Warranty, Supplier, Dispatch, ShopSettings, Courier,
)


# ============================================================
# Shared validators
# ============================================================
phone_validator = RegexValidator(
    regex=r'^(\+?88)?01[3-9]\d{8}$',
    message="Enter a valid Bangladeshi phone number (e.g., 01712345678)."
)


# Common Tailwind widget classes (used repeatedly below)
FIELD_CLS = (
    'w-full px-3 py-2 border border-slate-300 rounded-lg '
    'focus:outline-none focus:ring-2 focus:ring-orange-500 focus:border-orange-500 '
    'dark:bg-slate-800 dark:border-slate-700 dark:text-white'
)
SELECT_CLS = FIELD_CLS
DATE_CLS = FIELD_CLS
TEXTAREA_CLS = FIELD_CLS
FILE_CLS = (
    'w-full text-sm text-slate-500 dark:text-slate-400 '
    'file:mr-3 file:py-2 file:px-4 file:rounded-lg file:border-0 '
    'file:text-sm file:font-medium file:bg-orange-50 file:text-orange-700 '
    'hover:file:bg-orange-100 dark:file:bg-slate-800 dark:file:text-slate-200'
)
CHECK_CLS = 'w-4 h-4 text-orange-600 rounded focus:ring-orange-500'


# ============================================================
# Warranty Form (creation — NO supplier)
# ============================================================
class WarrantyForm(forms.ModelForm):
    """Warranty creation form. Supplier is assigned later via approval."""

    class Meta:
        model = Warranty
        fields = [
            'product_name', 'brand', 'model_number', 'serial_number',
            'problem_description', 'quantity',
            'customer_name', 'customer_phone', 'customer_address',
            'purchase_date', 'duration_value', 'duration_unit',
            'note', 'invoice_file',
        ]

        widgets = {
            'product_name': forms.TextInput(attrs={
                'class': FIELD_CLS,
                'placeholder': 'e.g., Samsung 43" LED TV',
            }),
            'brand': forms.TextInput(attrs={
                'class': FIELD_CLS,
                'placeholder': 'e.g., Samsung',
            }),
            'model_number': forms.TextInput(attrs={
                'class': FIELD_CLS,
                'placeholder': 'e.g., UA43T5300',
            }),
            'serial_number': forms.TextInput(attrs={
                'class': FIELD_CLS,
                'placeholder': 'e.g., SN-2026-ABC123',
            }),
            'problem_description': forms.Textarea(attrs={
                'class': TEXTAREA_CLS,
                'rows': 4,
                'placeholder': 'Describe the problem or product condition...',
            }),
            'quantity': forms.NumberInput(attrs={
                'class': FIELD_CLS,
                'min': 1,
            }),
            'customer_name': forms.TextInput(attrs={
                'class': FIELD_CLS,
                'placeholder': 'Customer full name',
            }),
            'customer_phone': forms.TextInput(attrs={
                'class': FIELD_CLS,
                'placeholder': '01XXXXXXXXX',
            }),
            'customer_address': forms.Textarea(attrs={
                'class': TEXTAREA_CLS,
                'rows': 2,
                'placeholder': 'Optional',
            }),
            'purchase_date': forms.DateInput(attrs={
                'type': 'date',
                'class': DATE_CLS,
            }),
            'duration_value': forms.NumberInput(attrs={
                'class': FIELD_CLS,
                'min': 1,
            }),
            'duration_unit': forms.Select(attrs={
                'class': SELECT_CLS,
            }),
            'note': forms.Textarea(attrs={
                'class': TEXTAREA_CLS,
                'rows': 2,
                'placeholder': 'Additional notes (optional)',
            }),
            'invoice_file': forms.FileInput(attrs={
                'class': FILE_CLS,
                'accept': 'image/*,application/pdf',
            }),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        # Validators
        self.fields['customer_phone'].validators.append(phone_validator)

        # Required flags
        self.fields['serial_number'].required = True
        self.fields['product_name'].required = True
        self.fields['problem_description'].required = True
        self.fields['customer_name'].required = True
        self.fields['customer_phone'].required = True

        # ✅ purchase_date is OPTIONAL
        self.fields['purchase_date'].required = False

        # Default duration for new entries
        if not self.instance.pk:
            self.fields['duration_value'].initial = 330
            self.fields['duration_unit'].initial = 'days'

    def clean_serial_number(self):
        serial = self.cleaned_data.get('serial_number', '').strip().upper()
        if not serial:
            raise forms.ValidationError("Serial number is required.")
        qs = Warranty.objects.filter(serial_number__iexact=serial)
        if self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise forms.ValidationError(
                f"Warranty with serial number '{serial}' already exists."
            )
        return serial

    def clean_purchase_date(self):
        # ✅ purchase_date is optional — None is allowed
        date = self.cleaned_data.get('purchase_date')
        if date and date > timezone.now().date():
            raise forms.ValidationError("Purchase date cannot be in the future.")
        return date


# ============================================================
# Warranty Approve Form (assign supplier)
# ============================================================
class WarrantyApproveForm(forms.ModelForm):
    """Approve a pending warranty — assign supplier."""

    class Meta:
        model = Warranty
        fields = ['supplier']
        widgets = {
            'supplier': forms.Select(attrs={'class': SELECT_CLS}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['supplier'].required = True
        self.fields['supplier'].queryset = Supplier.objects.filter(is_active=True).order_by('name')
        self.fields['supplier'].empty_label = "— Select Supplier —"


# ============================================================
# Supplier Form
# ============================================================
class SupplierForm(forms.ModelForm):
    class Meta:
        model = Supplier
        fields = ['name', 'contact_person', 'phone', 'email', 'address', 'is_active']
        widgets = {
            'name': forms.TextInput(attrs={
                'class': FIELD_CLS,
                'placeholder': 'e.g., Rahim Electronics',
            }),
            'contact_person': forms.TextInput(attrs={
                'class': FIELD_CLS,
                'placeholder': 'Contact person name',
            }),
            'phone': forms.TextInput(attrs={
                'class': FIELD_CLS,
                'placeholder': '01XXXXXXXXX',
            }),
            'email': forms.EmailInput(attrs={
                'class': FIELD_CLS,
                'placeholder': 'supplier@example.com',
            }),
            'address': forms.Textarea(attrs={
                'class': TEXTAREA_CLS,
                'rows': 3,
                'placeholder': 'Full address',
            }),
            'is_active': forms.CheckboxInput(attrs={'class': CHECK_CLS}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['phone'].validators.append(phone_validator)
        self.fields['name'].required = True
        self.fields['phone'].required = True

    def clean_name(self):
        name = self.cleaned_data.get('name', '').strip()
        if not name:
            raise forms.ValidationError("Supplier name is required.")
        qs = Supplier.objects.filter(name__iexact=name)
        if self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise forms.ValidationError(f"Supplier '{name}' already exists.")
        return name


# ============================================================
# Dispatch Form (create with selected warranties)
# ============================================================
class DispatchForm(forms.ModelForm):
    """Create dispatch. Courier comes from active Courier list."""

    class Meta:
        model = Dispatch
        fields = ['courier_name', 'tracking_number', 'dispatch_date', 'notes']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        active = Courier.objects.filter(is_active=True).order_by('name')
        choices = [('', '— Select Courier —')] + [(c.name, c.name) for c in active]

        self.fields['courier_name'] = forms.ChoiceField(
            choices=choices,
            required=True,
            widget=forms.Select(attrs={'class': SELECT_CLS}),
        )
        self.fields['tracking_number'] = forms.CharField(
            required=False,
            widget=forms.TextInput(attrs={
                'class': FIELD_CLS,
                'placeholder': 'Optional tracking number',
            }),
        )
        self.fields['dispatch_date'] = forms.DateField(
            required=False,
            initial=timezone.now,
            widget=forms.DateInput(attrs={
                'type': 'date',
                'class': DATE_CLS,
            }),
        )
        self.fields['notes'] = forms.CharField(
            required=False,
            widget=forms.Textarea(attrs={
                'class': TEXTAREA_CLS,
                'rows': 2,
                'placeholder': 'Optional notes',
            }),
        )


# ============================================================
# Shop Settings Form
# ============================================================
class ShopSettingsForm(forms.ModelForm):
    class Meta:
        model = ShopSettings
        fields = ['name', 'address', 'phone', 'email', 'footer_note']
        widgets = {
            'name': forms.TextInput(attrs={
                'class': FIELD_CLS,
                'placeholder': 'e.g., Rahim Electronics',
            }),
            'address': forms.Textarea(attrs={
                'class': TEXTAREA_CLS,
                'rows': 3,
                'placeholder': 'Full shop address',
            }),
            'phone': forms.TextInput(attrs={
                'class': FIELD_CLS,
                'placeholder': '01XXXXXXXXX',
            }),
            'email': forms.EmailInput(attrs={
                'class': FIELD_CLS,
                'placeholder': 'shop@example.com',
            }),
            'footer_note': forms.TextInput(attrs={
                'class': FIELD_CLS,
                'placeholder': 'Footer note for invoices',
            }),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['name'].required = True


# ============================================================
# Courier Form
# ============================================================
class CourierForm(forms.ModelForm):
    class Meta:
        model = Courier
        fields = ['name', 'phone', 'email', 'address', 'tracking_url', 'is_active']
        widgets = {
            'name': forms.TextInput(attrs={
                'class': FIELD_CLS,
                'placeholder': 'e.g., Sundarban Courier',
            }),
            'phone': forms.TextInput(attrs={
                'class': FIELD_CLS,
                'placeholder': '01XXXXXXXXX',
            }),
            'email': forms.EmailInput(attrs={
                'class': FIELD_CLS,
                'placeholder': 'courier@example.com',
            }),
            'address': forms.Textarea(attrs={
                'class': TEXTAREA_CLS,
                'rows': 2,
                'placeholder': 'Full address',
            }),
            'tracking_url': forms.URLInput(attrs={
                'class': FIELD_CLS,
                'placeholder': 'https://courier.com/track',
            }),
            'is_active': forms.CheckboxInput(attrs={'class': CHECK_CLS}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['name'].required = True

    def clean_name(self):
        name = self.cleaned_data.get('name', '').strip()
        if not name:
            raise forms.ValidationError("Courier name is required.")
        qs = Courier.objects.filter(name__iexact=name)
        if self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise forms.ValidationError(f"Courier '{name}' already exists.")
        return name