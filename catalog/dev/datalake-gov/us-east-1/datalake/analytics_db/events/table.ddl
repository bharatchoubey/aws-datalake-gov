CREATE EXTERNAL TABLE IF NOT EXISTS analytics_db.events (
  event_id STRING,
  event_time TIMESTAMP,
  user_id STRING,
  event_type STRING
)
PARTITIONED BY (
  dt STRING
)
STORED AS PARQUET
LOCATION 's3://example-datalake-bucket/events/'
