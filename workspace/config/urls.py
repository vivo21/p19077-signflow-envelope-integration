from django.urls import include, path

urlpatterns = [
    path("", include("contracts.urls")),
]
