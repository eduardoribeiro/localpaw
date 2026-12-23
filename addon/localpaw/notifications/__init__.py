"""A notification layer shared by every manufacturer (ADR-0019).

A manufacturer reports *conditions*; this package decides when to say something and where. Nothing in
here names a brand or a model, and nothing is sent anywhere the owner has not configured.
"""
from localpaw.notifications.conditions import Condition, Severity
from localpaw.notifications.engine import Notifier

__all__ = ["Condition", "Notifier", "Severity"]
