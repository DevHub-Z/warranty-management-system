# due/urls.py

from django.urls import path

from due.views import (
    collection_views,
    customer_views,
    due_list_views,
    due_views,
    ledger_views,
    report_views,
)
from due.views import firebase_import_views
# Single canonical implementation used by both due-entry and collection search UIs.
from due.views.due_views import customer_search
from due.views import due_import_views, collection_import_views
from due.views import unified_import_views


app_name = 'due'

urlpatterns = [
    # ── Customer ──────────────────────────────────────────
    path('customers/', customer_views.customer_list, name='customer_list'),
    path('customers/add/', customer_views.customer_add, name='customer_add'),
    path('customers/<int:pk>/edit/', customer_views.customer_edit, name='customer_edit'),
    path('customers/<int:pk>/delete/', customer_views.customer_delete, name='customer_delete'),
    path('customers/<int:pk>/detail/', customer_views.customer_detail, name='customer_detail'),
    path('customers/export/', customer_views.customer_export, name='customer_export'),

    # ── Due Entry ─────────────────────────────────────────
    path('due/entry/', due_views.due_entry, name='due_entry'),
    path('due/entry/customer-search/', customer_search, name='customer_search'),
    path('due/entry/save/', due_views.due_save, name='due_save'),

    # ── Due List ──────────────────────────────────────────
    path('due/list/', due_list_views.due_list, name='due_list'),
    path('due/<int:pk>/detail/', due_list_views.due_detail, name='due_detail'),
    path('due/<int:pk>/delete/', due_list_views.due_delete, name='due_delete'),
    path('due/export/', due_list_views.due_export, name='due_export'),

    # ── Due Report ────────────────────────────────────────
    path('due/report/', report_views.due_report, name='due_report'),
    path('due/report/export/', report_views.due_report_export, name='due_report_export'),



        # ── Due Import ──
    path('due/import/', due_import_views.due_import, name='due_import'),
    path('due/import/preview/', due_import_views.due_import_preview, name='due_import_preview'),
    path('due/import/confirm/', due_import_views.due_import_confirm, name='due_import_confirm'),
    path('due/import/template/', due_import_views.due_import_template, name='due_import_template'),

    # ── Collection Import ──
    path('collection/import/', collection_import_views.collection_import, name='collection_import'),
    path('collection/import/preview/', collection_import_views.collection_import_preview, name='collection_import_preview'),
    path('collection/import/confirm/', collection_import_views.collection_import_confirm, name='collection_import_confirm'),
    path('collection/import/template/', collection_import_views.collection_import_template, name='collection_import_template'),

    # ── Collection ────────────────────────────────────────
    path('collection/', collection_views.collection_list, name='collection_list'),
    path('collection/customer-search/', customer_search, name='collection_customer_search'),
    path('collection/save/', collection_views.collection_save, name='collection_save'),
    path('collection/<int:pk>/delete/', collection_views.payment_delete, name='payment_delete'),
    path('collection/export/', collection_views.collection_export, name='collection_export'),

    # ── Ledger ────────────────────────────────────────────
    path('ledger/', ledger_views.ledger_list, name='ledger_list'),
    path('ledger/search/', ledger_views.ledger_customer_search, name='ledger_customer_search'),
    path('ledger/<int:pk>/detail/', ledger_views.ledger_detail, name='ledger_detail'),
    path('ledger/<int:pk>/export/', ledger_views.ledger_customer_export, name='ledger_customer_export'),
    path('ledger/<int:pk>/print/', ledger_views.ledger_customer_print, name='ledger_customer_print'),
    path('ledger/export/', ledger_views.ledger_export, name='ledger_export'),

        # ✅ Customer import
    path('customers/import/', customer_views.customer_import, name='customer_import'),
    path('customers/import/process/', customer_views.customer_import_process, name='customer_import_process'),

    # due/urls.py
    path('customers/import/template/', customer_views.customer_import_template, name='customer_import_template'),
    
    # due/urls.py

    path('customers/import/preview/', customer_views.customer_import_preview,
        name='customer_import_preview'),
    path('customers/import/confirm/', customer_views.customer_import_confirm,
        name='customer_import_confirm'),




    path('firebase-import/', firebase_import_views.import_page,
         name='firebase_import_page'),
    path('firebase-import/preview/', firebase_import_views.import_preview,
         name='firebase_import_preview'),
    path('firebase-import/confirm/', firebase_import_views.import_confirm,
         name='firebase_import_confirm'),

        # ── Unified Import (Due + Collection) ──
    path('import/', unified_import_views.unified_import, name='unified_import'),
    path('import/preview/', unified_import_views.unified_import_preview, name='unified_import_preview'),
    path('import/confirm/', unified_import_views.unified_import_confirm, name='unified_import_confirm'),
    path('import/template/', unified_import_views.unified_import_template, name='unified_import_template'),

    


]