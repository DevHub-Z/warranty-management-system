from django.shortcuts import render, redirect, get_object_or_404
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth import get_user_model
from django.http import JsonResponse
from django.views.decorators.http import require_POST
from django import forms

from warranty.views.activity_views import log_activity


# ============================================================
# USER CREATE FORM
# ============================================================
class UserCreateForm(forms.ModelForm):
    password1 = forms.CharField(
        label='Password',
        widget=forms.PasswordInput(attrs={
            'class': 'w-full px-3 py-2 text-sm border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-orange-500 dark:bg-slate-800 dark:border-slate-700 dark:text-white',
            'placeholder': 'Enter password (min 8)',
        }),
        min_length=8,
    )
    password2 = forms.CharField(
        label='Confirm Password',
        widget=forms.PasswordInput(attrs={
            'class': 'w-full px-3 py-2 text-sm border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-orange-500 dark:bg-slate-800 dark:border-slate-700 dark:text-white',
            'placeholder': 'Confirm password',
        }),
    )

    class Meta:
        model = get_user_model()
        fields = ['username', 'first_name', 'last_name', 'email']
        widgets = {
            'username': forms.TextInput(attrs={
                'class': 'w-full px-3 py-2 text-sm border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-orange-500 dark:bg-slate-800 dark:border-slate-700 dark:text-white',
                'placeholder': 'Username',
            }),
            'first_name': forms.TextInput(attrs={
                'class': 'w-full px-3 py-2 text-sm border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-orange-500 dark:bg-slate-800 dark:border-slate-700 dark:text-white',
                'placeholder': 'First name',
            }),
            'last_name': forms.TextInput(attrs={
                'class': 'w-full px-3 py-2 text-sm border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-orange-500 dark:bg-slate-800 dark:border-slate-700 dark:text-white',
                'placeholder': 'Last name',
            }),
            'email': forms.EmailInput(attrs={
                'class': 'w-full px-3 py-2 text-sm border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-orange-500 dark:bg-slate-800 dark:border-slate-700 dark:text-white',
                'placeholder': 'user@example.com',
            }),
        }

    def clean_username(self):
        username = self.cleaned_data.get('username', '').strip()
        if not username:
            raise forms.ValidationError("Username is required.")
        User = get_user_model()
        if User.objects.filter(username__iexact=username).exists():
            raise forms.ValidationError(f"Username '{username}' already exists.")
        return username

    def clean(self):
        cleaned = super().clean()
        p1 = cleaned.get('password1')
        p2 = cleaned.get('password2')
        if p1 and p2 and p1 != p2:
            raise forms.ValidationError("Passwords do not match.")
        return cleaned

    def save(self, commit=True):
        user = super().save(commit=False)
        user.set_password(self.cleaned_data['password1'])
        # 2nd user / non-admin — staff true, superuser false
        user.is_staff = True
        user.is_superuser = False
        if commit:
            user.save()
        return user


# ============================================================
# USER LIST (admin only sees full list)
# ============================================================
@login_required
def user_list(request):
    User = get_user_model()

    # Only admin can manage users
    if not request.user.is_superuser:
        users = User.objects.filter(pk=request.user.pk)
        total_users = 1
        admin_count = 1 if request.user.is_superuser else 0
        staff_count = 0
    else:
        users = User.objects.all().order_by('-is_superuser', 'username')
        total_users = users.count()
        admin_count = users.filter(is_superuser=True).count()
        staff_count = users.filter(is_superuser=False).count()

    return render(request, 'warranty/user_list.html', {
        'users': users,
        'total_users': total_users,
        'admin_count': admin_count,
        'staff_count': staff_count,
        'form': UserCreateForm(),  # for modal
    })


# ============================================================
# USER CREATE (AJAX from modal)
# ============================================================
@login_required
@require_POST
def user_create(request):
    if not request.user.is_superuser:
        return JsonResponse({'success': False, 'error': 'Permission denied.'}, status=403)

    form = UserCreateForm(request.POST)
    if form.is_valid():
        user = form.save()
        log_activity(request.user, 'user_create', f'Created user {user.username}', 'User', user.pk)
        return JsonResponse({
            'success': True,
            'message': f"User '{user.username}' created successfully.",
        })

    errors = {f: [str(e) for e in errs] for f, errs in form.errors.items()}
    return JsonResponse({'success': False, 'errors': errors}, status=400)


# ============================================================
# USER DELETE (AJAX)
# ============================================================
@login_required
@require_POST
def user_delete(request, pk):
    if not request.user.is_superuser:
        return JsonResponse({'success': False, 'error': 'Permission denied.'}, status=403)

    User = get_user_model()
    user = get_object_or_404(User, pk=pk)

    if user.pk == request.user.pk:
        return JsonResponse({'success': False, 'error': 'You cannot delete your own account.'}, status=400)

    name = user.username
    user.delete()
    log_activity(request.user, 'user_delete', f'Deleted user {name}', 'User', None)
    return JsonResponse({'success': True, 'message': f"User '{name}' deleted."})