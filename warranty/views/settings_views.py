from django.shortcuts import render, redirect
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from warranty.models import ShopSettings
from warranty.forms import ShopSettingsForm


@login_required
def settings_page(request):
    """Shop settings — view & edit."""
    shop = ShopSettings.load()

    if request.method == 'POST':
        form = ShopSettingsForm(request.POST, request.FILES, instance=shop)
        if form.is_valid():
            form.save()
            messages.success(request, "Shop settings updated successfully.")
            return redirect('warranty:settings')
        else:
            messages.error(request, "Please correct the errors below.")
    else:
        form = ShopSettingsForm(instance=shop)

    return render(request, 'warranty/settings.html', {
        'form': form,
        'shop': shop,
    })