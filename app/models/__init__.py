"""Models package: pure domain models plus SQLAlchemy persistence models."""
from app.models.db import (
    AirlineModel,
    Base,
    NotificationLogModel,
    ProgramModel,
    RouteModel,
    SubscriptionModel,
    UserModel,
)
from app.models.domain import (
    AirlineInfo,
    AvailabilitySnapshot,
    EligibilityCategory,
    ParseResult,
    Program,
    SeasonPeriod,
    SubsidizedRoute,
)

__all__ = [
    "AirlineInfo",
    "AirlineModel",
    "AvailabilitySnapshot",
    "Base",
    "EligibilityCategory",
    "NotificationLogModel",
    "ParseResult",
    "Program",
    "ProgramModel",
    "RouteModel",
    "SeasonPeriod",
    "SubscriptionModel",
    "SubsidizedRoute",
    "UserModel",
]
