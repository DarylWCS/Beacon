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
