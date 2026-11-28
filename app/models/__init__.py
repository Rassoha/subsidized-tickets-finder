"""Models package: pure domain models plus SQLAlchemy persistence models."""
from app.models.domain import (
    AirlineInfo,
    AvailabilitySnapshot,
    EligibilityCategory,
    ParseResult,
    Program,
    SeasonPeriod,
    SubsidizedRoute,
)
from app.models.db import (
    AirlineModel,
    Base,
    NotificationLogModel,
    ProgramModel,
    RouteModel,
    SubscriptionModel,
    UserModel,
)

__all__ = [
    # Domain
    "AirlineInfo",
    "AvailabilitySnapshot",
    "EligibilityCategory",
    "ParseResult",
    "Program",
    "SeasonPeriod",
    "SubsidizedRoute",
    # Persistence
    "AirlineModel",
    "Base",
    "NotificationLogModel",
    "ProgramModel",
    "RouteModel",
    "SubscriptionModel",
    "UserModel",
]
