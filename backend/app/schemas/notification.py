from pydantic import BaseModel


class NotificationPreferencesRead(BaseModel):
    in_app_enabled: bool
    email_enabled: bool


class NotificationPreferencesUpdate(BaseModel):
    in_app_enabled: bool
    email_enabled: bool
