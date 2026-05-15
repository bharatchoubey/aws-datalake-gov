CREATE EXTERNAL TABLE IF NOT EXISTS finance_cln.product (
  product_id STRING,
  launch_date TIMESTAMP,
  price DECIMAL(6,3),
  etl_create_date DATE
)
PARTITIONED BY (
  etl_create_date STRING
)
STORED AS PARQUET
LOCATION 's3://finance-cln-bucket/product/'
