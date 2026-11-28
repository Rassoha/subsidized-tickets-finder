"""Service layer: business logic over repositories.

Services are the only place where multi-repository transactions happen:

    from app.services import (
        NotificationsService,
        RoutesService,
        SubscriptionsService,
        UserService,
    )
"""
from app.services.notifications_service import (
    DispatchStats,
    NotificationsService,
    PendingNotification,
    Sender,
)
from app.services.routes_service import PriceChange, RoutesService, SyncReport
from app.services.subscriptions_service import (
    SubscriptionError,
    SubscriptionsService,
)
from app.services.users_service import UserService

__all__ = [
    "DispatchStats",
    "NotificationsService",
    "PendingNotification",
    "PriceChange",
    "RoutesService",
    "Sender",
    "SubscriptionError",
    "SubscriptionsService",
    "SyncReport",
    "UserService",
]
