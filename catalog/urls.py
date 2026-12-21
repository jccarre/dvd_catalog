from django.urls import path

from . import views

app_name = "catalog"

urlpatterns = [
    path("", views.movie_list, name="list"),
    path("movie/<int:pk>/", views.movie_detail, name="detail"),
    path("movie/<int:pk>/edit/", views.MovieEditView.as_view(), name="edit"),
]
