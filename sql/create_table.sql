CREATE TABLE IF NOT EXISTS `YOUR_PROJECT.YOUR_DATASET.humidity` (
  device_id STRING NOT NULL,
  event_created_at TIMESTAMP NOT NULL,
  humidity INT64 NOT NULL
)
PARTITION BY DATE(event_created_at)
CLUSTER BY device_id;

CREATE TABLE IF NOT EXISTS `YOUR_PROJECT.YOUR_DATASET.illuminance` (
  device_id STRING NOT NULL,
  event_created_at TIMESTAMP NOT NULL,
  illuminance INT64 NOT NULL
)
PARTITION BY DATE(event_created_at)
CLUSTER BY device_id;

CREATE TABLE IF NOT EXISTS `YOUR_PROJECT.YOUR_DATASET.motion` (
  device_id STRING NOT NULL,
  event_created_at TIMESTAMP NOT NULL,
  motion BOOL NOT NULL
)
PARTITION BY DATE(event_created_at)
CLUSTER BY device_id;

CREATE TABLE IF NOT EXISTS `YOUR_PROJECT.YOUR_DATASET.temperature` (
  device_id STRING NOT NULL,
  event_created_at TIMESTAMP NOT NULL,
  temperature FLOAT64 NOT NULL
)
PARTITION BY DATE(event_created_at)
CLUSTER BY device_id;
