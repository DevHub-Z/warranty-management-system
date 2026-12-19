from django.urls import path
from .views import (
    dashboard_views, warranty_add_views, supplier_views,
    warranty_list_views, settings_views, dispatch_views,
    courier_views, global_search_views, activity_views, profile_views, user_views,
)

app_name = 'warranty'

urlpatterns = [
    # Dashboard
    path('', dashboard_views.dashboard, name='dashboard'),

    # Global Search
    path('search/', global_search_views.global_search, name='global_search'),

    # Activity
    path('activity/history/', activity_views.activity_history, name='activity_history'),
    path('activity/log/', activity_views.activity_log, name='activity_log'),

    # Warranty
    path('warranty/add/', warranty_add_views.warranty_add, name='warranty_add'),
    # warranty/urls.py
path('warranty/<int:pk>/edit/', warranty_add_views.warranty_edit, name='warranty_edit'),
    path('warranty/list/', warranty_list_views.warranty_list, name='warranty_list'),
    path('warranty/export/', warranty_list_views.warranty_export, name='warranty_export'),
    path('warranty/<int:pk>/invoice/', warranty_add_views.invoice_view, name='invoice'),
    path('warranty/<int:pk>/approve/', warranty_list_views.warranty_approve, name='warranty_approve'),
    path('warranty/<int:pk>/delete/', warranty_list_views.warranty_delete, name='warranty_delete'),
    path('warranty/<int:pk>/deliver/', warranty_list_views.warranty_deliver, name='warranty_deliver'),
    path('warranty/<int:pk>/challan/partial/', warranty_list_views.warranty_challan_partial, name='warranty_challan_partial'),

    # Supplier
    path('suppliers/', supplier_views.supplier_list, name='supplier_list'),
    path('suppliers/add/', supplier_views.supplier_add, name='supplier_add'),
    path('suppliers/create/', supplier_views.quick_add_supplier, name='quick_add_supplier'),
    path('suppliers/<int:pk>/edit/', supplier_views.supplier_edit, name='supplier_edit'),
    path('suppliers/<int:pk>/delete/', supplier_views.supplier_delete, name='supplier_delete'),

    # Dispatch
    path('dispatch/approved/', dispatch_views.approved_warranty_list, name='approved_warranty_list'),
    path('dispatch/list/', dispatch_views.dispatch_list, name='dispatch_list'),
    path('dispatch/create/', dispatch_views.dispatch_create, name='dispatch_create'),
    path('dispatch/export/', dispatch_views.dispatch_export, name='dispatch_export'),
    path('dispatch/<int:pk>/', dispatch_views.dispatch_detail, name='dispatch_detail'),
    path('dispatch/<int:pk>/advance/', dispatch_views.dispatch_advance, name='dispatch_advance'),
    path('dispatch/<int:pk>/delete/', dispatch_views.dispatch_delete, name='dispatch_delete'),
    path('dispatch/<int:pk>/track/', dispatch_views.dispatch_track, name='dispatch_track'),
    path('dispatch/<int:pk>/slip/', dispatch_views.dispatch_slip, name='dispatch_slip'),
    path('dispatch/<int:pk>/supplier/<int:supplier_pk>/advance/', dispatch_views.supplier_advance, name='supplier_advance'),
    path('dispatch/<int:pk>/detail-json/', dispatch_views.dispatch_detail_json, name='dispatch_detail_json'),
    path('dispatch/<int:pk>/challan/partial/', warranty_list_views.dispatch_challan_partial, name='dispatch_challan_partial'),

    # Courier
    path('courier/list/', courier_views.courier_list, name='courier_list'),
    path('courier/add/', courier_views.courier_add, name='courier_add'),
    path('courier/<int:pk>/edit/', courier_views.courier_edit, name='courier_edit'),
    path('courier/<int:pk>/delete/', courier_views.courier_delete, name='courier_delete'),
    path('courier/<int:pk>/view/', courier_views.courier_view, name='courier_view'),

    # Settings
    path('settings/', settings_views.settings_page, name='settings'),
    path('settings/backup/json/', settings_views.backup_export_json, name='backup_export_json'),
    path('settings/backup/csv/', settings_views.backup_export_csv, name='backup_export_csv'),
    path('settings/db/clear/', settings_views.database_clear, name='database_clear'),
    path('settings/db/migrate/', settings_views.database_migrate, name='database_migrate'),
    path('settings/backup/import/json/', settings_views.backup_import_json, name='backup_import_json'),
    path('settings/backup/import/csv/', settings_views.backup_import_csv, name='backup_import_csv'),

    # Profile & Password
    path('profile/', profile_views.profile_view, name='profile'),
    path('profile/change-password/', profile_views.change_password, name='change_password'),

    # User Management
    path('users/', user_views.user_list, name='user_list'),
    path('users/create/', user_views.user_create, name='user_create'),
    path('users/<int:pk>/delete/', user_views.user_delete, name='user_delete'),
]