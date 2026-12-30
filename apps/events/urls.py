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
        "organizer/events/<int:event_pk>/staff/",
        views.EventStaffListView.as_view(),
        name="organizer-event-staff-list",
    ),
    path(
        "organizer/events/<int:event_pk>/staff/<int:pk>/revoke/",
        views.EventStaffRevokeView.as_view(),
        name="organizer-event-staff-revoke",
    ),
    path(
        "staff-invitations/accept/",
        views.StaffInvitationAcceptView.as_view(),
        name="event-staff-accept",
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
