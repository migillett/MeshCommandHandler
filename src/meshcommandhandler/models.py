from enum import StrEnum, Enum, auto

from pydantic import BaseModel, Field


class TelemetryCheckStatus(Enum):
    GOOD = auto()
    BAD = auto()
    NOT_ENOUGH_DATA = auto()


class TelemetryType(StrEnum):
    TEMP = "temperature"
    HUM = "humidity"
    GPS = "gps"
    VOLT = "voltage"


class UserResponse(BaseModel):
    """Designates when we need to send a DM to a specific user"""

    message: str
    user_id: str


class Coordinates(BaseModel):
    latitude: float = Field(..., ge=-90.0, le=90.0, allow_inf_nan=False)
    longitude: float = Field(..., ge=-180.0, le=180.0, allow_inf_nan=False)

    def to_message(self) -> str:
        return f"{round(self.latitude, 6)},{round(self.longitude, 6)}"


class ChannelDetails(BaseModel):
    id: str
    name: str
    secret: str | None = None


class NodeDetails(BaseModel):
    node_id: str
    node_name: str
    raw_data: dict | None = None
    is_monitoring: bool = False
    is_admin: bool = False
    last_heard: int
