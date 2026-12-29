from django.urls import path

from . import views

urlpatterns = [
    path(
        "organizer-application/",
        views.OrganizerApplicationView.as_view(),
        name="organizer-application",
    ),
    path(
        "admin/organizer-applications/",
        views.AdminApplicationListView.as_view(),
        name="admin-organizer-application-list",
    ),
    path(
        "admin/organizer-applications/<int:pk>/approve/",
        views.AdminApproveView.as_view(),
        name="admin-organizer-application-approve",
    ),
    path(
        "admin/organizer-applications/<int:pk>/reject/",
        views.AdminRejectView.as_view(),
        name="admin-organizer-application-reject",
    ),
]
