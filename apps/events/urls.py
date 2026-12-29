from django.urls import path

from . import views

urlpatterns = [
    path(
        "organizer/events/",
        views.EventListView.as_view(),
        name="organizer-event-list",
    ),
    path(
        "organizer/events/<int:pk>/",
        views.EventDetailView.as_view(),
        name="organizer-event-detail",
    ),
    path(
        "organizer/categories/",
        views.CategoryListView.as_view(),
        name="organizer-category-list",
    ),
    path(
        "organizer/venues/",
        views.VenueListView.as_view(),
        name="organizer-venue-list",
    ),
]
