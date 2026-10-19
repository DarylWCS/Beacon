from pydantic import BaseModel


class EventClickhouseConnectionResponse(BaseModel):
    connection_id: str | None = None
    connection_name: str | None = None
    conn_type: str | None = None


class EventClickhouseConnectionUpdate(BaseModel):
    connection_id: str | None = None


class QueryClickhouseConnectionResponse(BaseModel):
    connection_id: str | None = None
    connection_name: str | None = None
    conn_type: str | None = None


class QueryClickhouseConnectionUpdate(BaseModel):
    connection_id: str | None = None


class OdataClickhouseConnectionResponse(BaseModel):
    connection_id: str | None = None
    connection_name: str | None = None
    conn_type: str | None = None


class OdataClickhouseConnectionUpdate(BaseModel):
    connection_id: str | None = None


class CdcSourceConnectionResponse(BaseModel):
    connection_id: str | None = None
    connection_name: str | None = None
    conn_type: str | None = None


class CdcSourceConnectionUpdate(BaseModel):
    connection_id: str | None = None


class TenantTimezoneResponse(BaseModel):
    timezone: str
    source: str            # 'tenant' (the registry) | 'default' (not seeded yet)
    note: str = ""


class TenantTimezoneUpdate(BaseModel):
    timezone: str
