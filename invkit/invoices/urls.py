from django.urls import path

from .views import (
    InvoiceApplyView,
    InvoiceDetailView,
    InvoiceListCreateView,
    InvoiceRedReversalView,
    ReconcileView,
    invoice_callback,
)

urlpatterns = [
    path("invoices/", InvoiceListCreateView.as_view()),
    path("invoices/apply/", InvoiceApplyView.as_view()),
    path("invoices/callback/", invoice_callback),
    path("invoices/<str:invoice_no>/red-reversals/", InvoiceRedReversalView.as_view()),
    path("invoices/<str:identifier>/", InvoiceDetailView.as_view()),
    path("reconcile/run/", ReconcileView.as_view()),
]
