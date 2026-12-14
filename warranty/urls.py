from django.urls import path
from .views import (
    dashboard_views, warranty_add_views, supplier_views,
    warranty_list_views, settings_views, dispatch_views,
)

app_name = 'warranty'

urlpatterns = [
    # Dashboard
    path('', dashboard_views.dashboard, name='dashboard'),

    # Warranty
    path('warranty/add/', warranty_add_views.warranty_add, name='warranty_add'),
    path('warranty/list/', warranty_list_views.warranty_list, name='warranty_list'),
    path('warranty/<int:pk>/invoice/', warranty_add_views.invoice_view, name='invoice'),
    path('warranty/<int:pk>/approve/', warranty_list_views.warranty_approve, name='warranty_approve'),
    path('warranty/<int:pk>/delete/', warranty_list_views.warranty_delete, name='warranty_delete'),

    # Supplier
    path('suppliers/', supplier_views.supplier_list, name='supplier_list'),
    path('suppliers/add/', supplier_views.supplier_add, name='supplier_add'),
    path('suppliers/<int:pk>/edit/', supplier_views.supplier_edit, name='supplier_edit'),
    path('suppliers/<int:pk>/delete/', supplier_views.supplier_delete, name='supplier_delete'),

      # Dispatch
    path('dispatch/list/', dispatch_views.dispatch_list, name='dispatch_list'),
    path('dispatch/create/', dispatch_views.dispatch_create, name='dispatch_create'),
    path('dispatch/<int:pk>/detail/', dispatch_views.dispatch_detail, name='dispatch_detail'),
    path('dispatch/<int:pk>/advance/', dispatch_views.dispatch_advance, name='dispatch_advance'),
    path('dispatch/<int:pk>/delete/', dispatch_views.dispatch_delete, name='dispatch_delete'),

    # Approved warranties ready to dispatch
    path('dispatch/ready/', dispatch_views.approved_warranty_list, name='approved_warranty_list'),
    path('warranty/<int:pk>/challan/partial/', warranty_list_views.warranty_challan_partial, name='warranty_challan_partial'),


    




    # Courier
    path('courier/list/', dispatch_views.courier_list, name='courier_list'),
    path('courier/add/', dispatch_views.courier_add, name='courier_add'),
    path('courier/<int:pk>/edit/', dispatch_views.courier_edit, name='courier_edit'),
    path('courier/<int:pk>/delete/', dispatch_views.courier_delete, name='courier_delete'),
    path('courier/<int:pk>/view/', dispatch_views.courier_view, name='courier_view'),

    # Settings
    path('settings/', settings_views.settings_page, name='settings'),
]