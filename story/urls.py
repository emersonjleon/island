from django.urls import path

from . import views

app_name = "story"

urlpatterns = [
    path("", views.story_map, name="map"),
    path("start/<str:mission_id>/", views.start, name="start"),
    path("opening/<str:code>/", views.opening, name="opening"),
]
