# due/context_processors.py

from due.models import Customer


def due_summary(request):
    """Send due summary to all templates (for sidebar)."""
    if not request.user.is_authenticated:
        return {}

    try:
        total_due = 0   # Due model যোগ হলে: Due.objects.aggregate(Sum('amount')) ...
        total_customers = Customer.objects.count()
        due_customers = 0
        return {
            'due_total': total_due,
            'due_customers_count': due_customers,
            'due_customers_total': total_customers,
        }
    except Exception:
        return {
            'due_total': 0,
            'due_customers_count': 0,
            'due_customers_total': 0,
        }