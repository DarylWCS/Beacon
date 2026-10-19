export interface EventClickhouseConnection {
  connection_id: string | null;
  connection_name: string | null;
  conn_type: string | null;
}

// Which ClickHouse ct-query reads. Unset means it inherits the event storage one.
export type QueryClickhouseConnection = EventClickhouseConnection;

// Which DB2 connection the CDC service polls. Unset means its DB2_DSN env value.
export type CdcSourceConnection = EventClickhouseConnection;

// Which ClickHouse ct-odata reads: a reader account registered to one tenant. No fallback.
export type OdataClickhouseConnection = EventClickhouseConnection;
