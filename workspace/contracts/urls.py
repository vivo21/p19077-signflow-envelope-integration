from django.urls import path

from . import views

urlpatterns = [
    path("api/contracts/", views.contracts_collection, name="contracts-collection"),
    path("api/contracts/<int:contract_id>/", views.contract_detail, name="contract-detail"),
    path("api/contracts/<int:contract_id>/submit/", views.contract_submit, name="contract-submit"),
]
