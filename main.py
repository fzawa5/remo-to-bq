import logging
import os
from datetime import datetime, timezone
from typing import Any

import functions_framework
import requests
from google.cloud import bigquery


LOGGER = logging.getLogger(__name__)

NATURE_API_URL = os.getenv("NATURE_API_URL", "https://api.nature.global/1/devices")
NATURE_API_TOKEN = os.getenv("NATURE_API_TOKEN")
REQUEST_TIMEOUT_SECONDS = int(os.getenv("REQUEST_TIMEOUT_SECONDS", "30"))

SENSOR_CONFIGS = {
    "humidity": {
        "api_key": "hu",
        "table": os.getenv("BQ_TABLE_HUMIDITY"),
        "value_field": "humidity",
        "value_converter": lambda v: int(v),
    },
    "illuminance": {
        "api_key": "il",
        "table": os.getenv("BQ_TABLE_ILLUMINANCE"),
        "value_field": "illuminance",
        "value_converter": lambda v: int(v),
    },
    "motion": {
        "api_key": "mo",
        "table": os.getenv("BQ_TABLE_MOTION"),
        "value_field": "motion",
        "value_converter": lambda v: bool(int(v)) if isinstance(v, (int, float, str)) else bool(v),
    },
    "temperature": {
        "api_key": "te",
        "table": os.getenv("BQ_TABLE_TEMPERATURE"),
        "value_field": "temperature",
        "value_converter": lambda v: float(v),
    },
}

API_KEY_TO_SENSOR = {
    config["api_key"]: sensor_name for sensor_name, config in SENSOR_CONFIGS.items()
}


def _parse_rfc3339(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


def _fetch_devices() -> list[dict[str, Any]]:
    if not NATURE_API_TOKEN:
        raise ValueError("NATURE_API_TOKEN is not set")

    headers = {"Authorization": f"Bearer {NATURE_API_TOKEN}"}
    response = requests.get(NATURE_API_URL, headers=headers, timeout=REQUEST_TIMEOUT_SECONDS)
    response.raise_for_status()
    data = response.json()
    if not isinstance(data, list):
        raise ValueError("Nature API response must be a JSON array")
    return data


def _extract_rows_by_sensor(devices: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    rows_by_sensor: dict[str, list[dict[str, Any]]] = {sensor_name: [] for sensor_name in SENSOR_CONFIGS}
    for device in devices:
        device_id = device.get("id")
        newest_events = device.get("newest_events") or {}
        if not device_id or not isinstance(newest_events, dict):
            continue

        for event_type, payload in newest_events.items():
            sensor_name = API_KEY_TO_SENSOR.get(event_type)
            if sensor_name is None:
                continue
            if not isinstance(payload, dict):
                continue

            created_at = payload.get("created_at")
            val = payload.get("val")
            if created_at is None or val is None:
                continue

            config = SENSOR_CONFIGS[sensor_name]
            try:
                typed_value = config["value_converter"](val)
            except (TypeError, ValueError):
                LOGGER.warning(
                    "Skip invalid value. device_id=%s event_type=%s val=%s",
                    device_id,
                    event_type,
                    val,
                )
                continue

            row = {
                "device_id": str(device_id),
                "event_created_at": created_at,
                config["value_field"]: typed_value,
            }
            rows_by_sensor[sensor_name].append(row)
    return rows_by_sensor


def _load_latest_created_at_map(
    client: bigquery.Client, table_id: str, rows: list[dict[str, Any]]
) -> dict[str, datetime]:
    unique_device_ids = sorted({row["device_id"] for row in rows})
    if not unique_device_ids:
        return {}

    query = f"""
        SELECT
          t.device_id,
          MAX(t.event_created_at) AS max_created_at
        FROM `{table_id}` AS t
        WHERE t.device_id IN UNNEST(@device_ids)
        GROUP BY t.device_id
    """
    job_config = bigquery.QueryJobConfig(
        query_parameters=[
            bigquery.ArrayQueryParameter("device_ids", "STRING", unique_device_ids)
        ]
    )
    results = client.query(query, job_config=job_config).result()

    latest_map: dict[str, datetime] = {}
    for row in results:
        if row["max_created_at"] is None:
            continue
        latest_map[row["device_id"]] = row["max_created_at"].astimezone(timezone.utc)
    return latest_map


def _filter_new_rows(
    rows: list[dict[str, Any]], latest_map: dict[str, datetime]
) -> list[dict[str, Any]]:
    new_rows: list[dict[str, Any]] = []
    for row in rows:
        key = row["device_id"]
        current_created_at = _parse_rfc3339(row["event_created_at"])
        previous_created_at = latest_map.get(key)
        if previous_created_at is None or current_created_at > previous_created_at:
            new_rows.append(row)
    return new_rows


def _validate_required_tables() -> list[str]:
    missing = []
    for sensor, config in SENSOR_CONFIGS.items():
        if not config["table"]:
            missing.append(sensor)
    return missing


@functions_framework.http
def collect_sensor_data(request):
    del request
    missing_tables = _validate_required_tables()
    if missing_tables:
        return (
            {
                "message": "Missing table environment variables",
                "missing_sensors": missing_tables,
            },
            500,
        )

    try:
        devices = _fetch_devices()
        rows_by_sensor = _extract_rows_by_sensor(devices)
        total_candidates = sum(len(rows) for rows in rows_by_sensor.values())
        if total_candidates == 0:
            return ({"message": "No newest_events found", "inserted_rows": 0}, 200)

        client = bigquery.Client()
        inserted_counts: dict[str, int] = {}

        for sensor, candidate_rows in rows_by_sensor.items():
            if not candidate_rows:
                inserted_counts[sensor] = 0
                continue

            table_id = SENSOR_CONFIGS[sensor]["table"]
            latest_map = _load_latest_created_at_map(client, table_id, candidate_rows)
            rows_to_insert = _filter_new_rows(candidate_rows, latest_map)

            if not rows_to_insert:
                inserted_counts[sensor] = 0
                continue

            row_ids = [f"{row['device_id']}:{row['event_created_at']}" for row in rows_to_insert]
            errors = client.insert_rows_json(table_id, rows_to_insert, row_ids=row_ids)
            if errors:
                LOGGER.error("BigQuery insert errors on sensor=%s: %s", sensor, errors)
                return (
                    {
                        "message": "Failed to insert rows",
                        "sensor": sensor,
                        "errors": errors,
                    },
                    500,
                )
            inserted_counts[sensor] = len(rows_to_insert)

        total_inserted = sum(inserted_counts.values())
        if total_inserted == 0:
            return (
                {
                    "message": "No updated events",
                    "inserted_rows": 0,
                    "per_sensor": inserted_counts,
                },
                200,
            )

        return (
            {
                "message": "Inserted updated events",
                "candidate_rows": total_candidates,
                "inserted_rows": total_inserted,
                "per_sensor": inserted_counts,
            },
            200,
        )
    except requests.RequestException as exc:
        LOGGER.exception("Nature API request failed: %s", exc)
        return ({"message": "Nature API request failed", "error": str(exc)}, 502)
    except Exception as exc:  # pylint: disable=broad-except
        LOGGER.exception("Unhandled error: %s", exc)
        return ({"message": "Unhandled error", "error": str(exc)}, 500)
