"""Repositories: thin data-access layer over SQLAlchemy sessions.

Repositories work with domain models (``app.models.domain``) where possible,
so services stay persistence-agnostic and unit-testable with mocks.
"""
from app.repositories.notifications_repo import NotificationsRepository
from app.repositories.routes_repo import RoutesRepository, UpsertStatus
from app.repositories.subscriptions_repo import SubscriptionsRepository
from app.repositories.users_repo import UsersRepository

__all__ = [
    "NotificationsRepository",
    "RoutesRepository",
    "SubscriptionsRepository",
    "UpsertStatus",
    "UsersRepository",
]
