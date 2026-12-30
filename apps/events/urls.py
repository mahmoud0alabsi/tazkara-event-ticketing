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
        "organizer/events/<int:pk>/publish/",
        views.EventPublishView.as_view(),
        name="organizer-event-publish",
    ),
    path(
        "organizer/events/<int:pk>/postpone/",
        views.EventPostponeView.as_view(),
        name="organizer-event-postpone",
    ),
    path(
        "organizer/events/<int:pk>/cancel/",
        views.EventCancelView.as_view(),
        name="organizer-event-cancel",
    ),
    path(
        "organizer/events/<int:event_pk>/ticket-types/",
        views.TicketTypeListView.as_view(),
        name="organizer-ticket-type-list",
    ),
    path(
        "organizer/events/<int:event_pk>/ticket-types/<int:pk>/",
        views.TicketTypeDetailView.as_view(),
        name="organizer-ticket-type-detail",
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
