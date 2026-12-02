from typing import Optional, List, Dict, Any, Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator
from uuid import UUID

class DeviceState(BaseModel):
    """
    Cleaned device state. 
    ConfigDict(extra='ignore') strips out messy Zigbee link qualities and metadata,
    ignoring any fields not explicitly defined here. We can add common attributes as needed.
    """
    model_config = ConfigDict(extra='ignore')

    # General Attributes
    linkquality: Optional[int] = None
    ieee_address: Optional[str] = None
    friendly_name: Optional[str] = None
    # Only for members (core/access.py): "view" or "control", so the UI can hide controls.
    access: Optional[str] = None
    
    # Lights / Switches
    state: Optional[str] = None
    brightness: Optional[int] = None
    color_temp: Optional[int] = None
    color: Optional[Dict[str, Any]] = None  # e.g. {"x": 0.5, "y": 0.5} or {"hue": 27, "saturation": 92}
    # "color_temp" (white) or "xy"/"hs" (a colour) on colour bulbs
    color_mode: Optional[str] = None
    # {"execute_if_off": bool}: the bulb keeps colour/warmth changes made while it's off
    color_options: Optional[Dict[str, Any]] = None
    
    # Sensors
    temperature: Optional[float] = None
    temperature_units: Optional[str] = None
    humidity: Optional[float] = None
    battery: Optional[int] = None
    battery_low: Optional[bool] = None
    # Event sensors and remotes (Z2M: contact true = closed; action = last button press)
    contact: Optional[bool] = None
    occupancy: Optional[bool] = None
    water_leak: Optional[bool] = None
    smoke: Optional[bool] = None
    vibration: Optional[bool] = None
    tamper: Optional[bool] = None
    action: Optional[str] = None
    # Presence sensors (mmWave, e.g. Aqara FP300): presence is the radar+PIR verdict,
    # pir_detection the PIR alone, target_distance metres to the nearest person.
    presence: Optional[bool] = None
    pir_detection: Optional[bool] = None
    target_distance: Optional[float] = None
    illuminance: Optional[float] = None
    # Added by the gateway: when presence/occupancy last flipped (ISO, UTC)
    presence_changed_at: Optional[str] = None
    # Added by the gateway: the last report that said someone was there (ISO, UTC)
    last_motion_at: Optional[str] = None
    # Their settings (shown and set in the device drawer)
    absence_delay_timer: Optional[int] = None
    motion_sensitivity: Optional[str] = None
    presence_detection_options: Optional[str] = None
    detection_range: Optional[int] = None  # FP300: bitmask of 24 slices of 0.25 m, nearest first
    led_disabled_night: Optional[bool] = None
    # Last message from the device (Z2M advanced.last_seen: ISO_8601)
    last_seen: Optional[str] = None
    # Z2M OTA status: {"state": "idle"|"available"|"scheduled"|"updating", "progress", ...}
    update: Optional[Dict[str, Any]] = None

    # Smart Plugs
    power: Optional[float] = None
    voltage: Optional[float] = None
    energy: Optional[float] = None

class DeviceStateResponse(DeviceState):
    """Adds the friendly_name to the state for individual device queries."""
    friendly_name: str

class DeviceListResponse(BaseModel):
    """Response model for the full home state."""
    count: int
    # A dictionary mapping friendly_name to its cleaned state
    devices: Dict[str, DeviceState]

class ColorOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")
    execute_if_off: bool


# Sanity limits for colour temperature in mired. Each bulb has its own narrower range
# (Z2M's exposes; e.g. 142-454 for the Third Reality colour bulbs, 153-454 for Hue), which the
# UI scales warmth to; Z2M clamps anything outside it.
MIRED_MIN, MIRED_MAX = 50, 1000


class ColorSet(BaseModel):
    """A colour, one way: {"hex": "#ff8800"}, {"x", "y"} (CIE) or {"hue", "saturation"} (0-360, 0-100)."""
    model_config = ConfigDict(extra="forbid")
    hex: Optional[str] = Field(None, pattern=r"^#[0-9a-fA-F]{6}$")
    x: Optional[float] = Field(None, ge=0, le=1)
    y: Optional[float] = Field(None, ge=0, le=1)
    hue: Optional[float] = Field(None, ge=0, le=360)
    saturation: Optional[float] = Field(None, ge=0, le=100)

    @model_validator(mode="after")
    def _one_form(self):
        forms = [self.hex is not None,
                 self.x is not None or self.y is not None,
                 self.hue is not None or self.saturation is not None]
        if sum(forms) != 1:
            raise ValueError("give a colour as hex, as x and y, or as hue and saturation")
        if forms[1] and (self.x is None or self.y is None):
            raise ValueError("a colour as x/y needs both x and y")
        if forms[2] and (self.hue is None or self.saturation is None):
            raise ValueError("a colour as hue/saturation needs both")
        return self


class DeviceSetRequest(BaseModel):
    state: Optional[Literal["ON", "OFF", "TOGGLE"]] = None
    brightness: Optional[int] = Field(None, ge=0, le=254)
    color_temp: Optional[int] = Field(None, ge=MIRED_MIN, le=MIRED_MAX)
    # Colour bulbs only (checked against the device's exposes, core/device_caps.py).
    color: Optional[ColorSet] = None
    # A light effect the device lists (blink, breathe, colorloop, ...). Write-only: never reported back.
    effect: Optional[str] = Field(None, pattern=r"^[a-z0-9_]{1,40}$")
    transition: Optional[float] = Field(None, ge=0)
    # Presence sensor settings (Z2M's FP300 ranges)
    absence_delay_timer: Optional[int] = Field(None, ge=1, le=300)
    motion_sensitivity: Optional[Literal["low", "medium", "high"]] = None
    presence_detection_options: Optional[Literal["both", "mmwave", "pir"]] = None
    detection_range: Optional[int] = Field(None, ge=1, le=(1 << 24) - 1)
    led_disabled_night: Optional[bool] = None
    # Write-only command: the sensor never reports it back, so it's sent without waiting
    # (WRITE_ONLY_FIELDS, routes.py).
    spatial_learning: Optional[Literal["Start Learning"]] = None
    # Light setting (Zigbee ExecuteIfOff): keep warmth/colour changes sent while the light is off.
    color_options: Optional[ColorOptions] = None

    model_config = ConfigDict(extra="ignore")

    @model_validator(mode="after")
    def _color_or_white(self):
        if self.color is not None and self.color_temp is not None:
            raise ValueError("set either a colour or a warmth (color_temp), not both")
        return self


class DeviceOptionsRequest(BaseModel):
    """Z2M device options the app manages. transition: seconds, None = Z2M's default (instant)."""
    model_config = ConfigDict(extra="forbid")
    transition: Optional[float] = Field(..., ge=0, le=60)


# DeviceSetRequest fields that the device never confirms with a state report.
WRITE_ONLY_FIELDS = {"spatial_learning", "effect"}

class RPCResponse(BaseModel):
    status: str
    transaction: str
    data: Optional[dict] = None

class GroupMember(BaseModel):
    """Represents a device endpoint that belongs to a group."""
    endpoint: int
    ieee_address: str
    
    model_config = ConfigDict(extra="ignore")

class GroupInfo(BaseModel):
    """Information about a specific Zigbee group."""
    id: int
    friendly_name: str
    members: List[GroupMember] = Field(default_factory=list)
    
    model_config = ConfigDict(extra="ignore")

class BridgeHealthResponse(BaseModel):
    healthy: bool
    status: str
    
    model_config = ConfigDict(extra="ignore")

class BridgeInfoResponse(BaseModel):
    version: str
    commit: Optional[str] = None
    # Pairing window (Z2M 2.x): permit_join_end is ms since the epoch
    permit_join: Optional[bool] = None
    permit_join_end: Optional[int] = None
    coordinator: Optional[dict] = None
    network: Optional[dict] = None
    
    model_config = ConfigDict(extra="ignore")

class PermitJoinRequest(BaseModel):
    # Time in seconds to allow joining. Z2M max is 254. 
    # Setting time to 0 disables joining.
    value: bool = True
    time: Optional[int] = Field(254, ge=0, le=254)
    
    model_config = ConfigDict(extra="ignore")

class GroupCreateRequest(BaseModel):
    friendly_name: str
        
    model_config = ConfigDict(extra="ignore")

class GroupMemberRequest(BaseModel):
    device: str
    
    model_config = ConfigDict(extra="ignore")

class RenameRequest(BaseModel):
    new_name: str
    
    model_config = ConfigDict(extra="ignore")

class HomeBase(BaseModel):
    nickname: str = Field(default="My Smart Home", max_length=100)
    address: Optional[str] = None
    timezone: str = Field(default="UTC", max_length=50)
    # Make lat/lon optional so the user only has to provide the address!
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    bottom_floor: int = Field(default=1, description="Lowest floor number (e.g., -1 for basement)")
    top_floor: int = Field(default=1, description="Highest floor number")

    @model_validator(mode="after")
    def validate_floors(self) -> "HomeBase":
        if self.bottom_floor > self.top_floor:
            raise ValueError("bottom_floor cannot be greater than top_floor")
        return self

class ResidentIn(BaseModel):
    """One resident in a home profile save. `id` is an existing resident's (omit for a new one);
    `user_id` links them to an account (null = no account)."""
    id: Optional[UUID] = None
    name: str = Field(default="", max_length=50)
    user_id: Optional[UUID] = None

class ResidentOut(BaseModel):
    id: UUID
    name: str
    # Only when the viewer may see that person (core/access.py can_see_person); `linked` says
    # there is a link either way, so a member's save keeps one they can't see.
    user_id: Optional[UUID] = None
    username: Optional[str] = None
    linked: bool = False

class HomeUpdate(HomeBase):
    # None = leave the residents as they are; a list replaces them (the count is its length).
    residents: Optional[List[ResidentIn]] = Field(default=None, max_length=50)

class HomeResponse(HomeBase):
    id: UUID
    weather_grid: Optional[Dict[str, Any]] = None
    residents: List[ResidentOut] = []

    class Config:
        from_attributes = True

class ZoneBase(BaseModel):
    name: str
    zone_type: str = "room"
    floor_level: int = 1
    shape_type: str = "rectangle"
    width: float = Field(default=100.00, description="Relative width of the room")
    height: float = Field(default=100.00, description="Relative height of the room")
    pos_x: float = Field(default=0.00, description="Macro X position on floor plan")
    pos_y: float = Field(default=0.00, description="Macro Y position on floor plan")
    color: Optional[str] = Field(default="#64748b", description="Hex color code for the room")

class ZoneCreate(ZoneBase):
    pass

class ZoneUpdateLayout(BaseModel):
    width: float
    height: float
    pos_x: float
    pos_y: float

class ZoneResponse(ZoneBase):
    id: UUID
    display_order: int
    
    class Config:
        from_attributes = True

class PlacementUpdate(BaseModel):
    ieee_address: str
    zone_id: Optional[UUID] = None
    pos_x: float = Field(..., ge=0.0, le=100.0, description="Micro X percentage")
    pos_y: float = Field(..., ge=0.0, le=100.0, description="Micro Y percentage")

class BatchPlacementUpdate(BaseModel):
    placements: List[PlacementUpdate]

class ZoneRename(BaseModel):
    name: str
    color: Optional[str]

class PlacementResponse(BaseModel):
    ieee_address: str
    zone_id: Optional[UUID]
    pos_x: float
    pos_y: float
    pos_z: float

    class Config:
        from_attributes = True