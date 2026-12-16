from django.shortcuts import render, redirect
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth import update_session_auth_hash, get_user_model
from django.contrib.auth.forms import PasswordChangeForm
from django import forms

from warranty.views.activity_views import log_activity


# ============================================================
# PROFILE FORM (with username)
# ============================================================
class ProfileForm(forms.ModelForm):
    class Meta:
        model = get_user_model()
        fields = ['username', 'first_name', 'last_name', 'email']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['username'].widget = forms.TextInput(attrs={
            'class': 'w-full px-3 py-2 border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-orange-500 dark:bg-slate-800 dark:border-slate-700 dark:text-white',
            'placeholder': 'Username',
        })
        self.fields['first_name'].widget = forms.TextInput(attrs={
            'class': 'w-full px-3 py-2 border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-orange-500 dark:bg-slate-800 dark:border-slate-700 dark:text-white',
            'placeholder': 'First name',
        })
        self.fields['last_name'].widget = forms.TextInput(attrs={
            'class': 'w-full px-3 py-2 border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-orange-500 dark:bg-slate-800 dark:border-slate-700 dark:text-white',
            'placeholder': 'Last name',
        })
        self.fields['email'].widget = forms.EmailInput(attrs={
            'class': 'w-full px-3 py-2 border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-orange-500 dark:bg-slate-800 dark:border-slate-700 dark:text-white',
            'placeholder': 'your@email.com',
        })

    def clean_username(self):
        username = self.cleaned_data.get('username', '').strip()
        if not username:
            raise forms.ValidationError("Username is required.")

        User = get_user_model()
        qs = User.objects.filter(username__iexact=username)
        if self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise forms.ValidationError(f"Username '{username}' is already taken.")
        return username


# ============================================================
# PROFILE VIEW
# ============================================================
@login_required
def profile_view(request):
    if request.method == 'POST':
        old_username = request.user.username
        form = ProfileForm(request.POST, instance=request.user)
        if form.is_valid():
            user = form.save()

            if user.username != old_username:
                request.session['_auth_user_id'] = str(user.pk)
                request.session.save()

            log_activity(request.user, 'profile_update', 'Updated profile', 'User', request.user.pk)
            messages.success(request, "Profile updated successfully.")
            return redirect('warranty:profile')
        else:
            messages.error(request, "Please correct the errors below.")
    else:
        form = ProfileForm(instance=request.user)

    # Team members — admin only
    if request.user.is_superuser:
        User = get_user_model()
        all_users = User.objects.all().order_by('-is_superuser', 'username')
        users_context = {
            'users': all_users,
            'total_users': all_users.count(),
        }
    else:
        users_context = {}

    return render(request, 'warranty/profile.html', {
        'form': form,
        'user_obj': request.user,
        **users_context,
    })


# ============================================================
# CHANGE PASSWORD VIEW
# ============================================================
@login_required
def change_password(request):
    if request.method == 'POST':
        form = PasswordChangeForm(user=request.user, data=request.POST)
        if form.is_valid():
            user = form.save()
            update_session_auth_hash(request, user)

            log_activity(request.user, 'password_change', 'Changed password', 'User', request.user.pk)
            messages.success(request, "Password changed successfully.")
            return redirect('warranty:profile')
        else:
            messages.error(request, "Please correct the errors below.")
    else:
        form = PasswordChangeForm(user=request.user)

    for name, field in form.fields.items():
        field.widget.attrs.update({
            'class': 'w-full px-3 py-2 pr-10 text-sm border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-orange-500 dark:bg-slate-800 dark:border-slate-700 dark:text-white',
        })

    return render(request, 'warranty/change_password.html', {
        'form': form,
    })