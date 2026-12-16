from warranty.models import ShopSettings


def shop_settings(request):
    """Make shop settings available to all templates as both 'shop' and 'shop_settings'."""
    shop = ShopSettings.load()
    return {
        'shop': shop,
        'shop_settings': shop,
    }