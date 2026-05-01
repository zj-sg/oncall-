"""Local monitoring MCP server backed by real process metrics.

This server resolves a requested service name to a running Windows service
or local process, then collects live CPU and memory samples from the matching
processes. It is intended to replace the previous mock/random monitoring data.
"""

from __future__ import annotations

import functools
import json
import logging
import os
import time
from datetime import datetime, timedelta
from typing import Any, Dict, Iterable, List, Optional

import psutil
from fastmcp import FastMCP


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger("Monitor_MCP_Server")

mcp = FastMCP("Monitor")

CPU_ALERT_THRESHOLD = 80.0
MEMORY_ALERT_THRESHOLD = 70.0
DEFAULT_SAMPLE_COUNT = 5
DEFAULT_SAMPLE_INTERVAL_SECONDS = 0.5
MAX_SAMPLE_COUNT = 8
MAX_SAMPLE_INTERVAL_SECONDS = 1.0


def log_tool_call(func):
    """Log tool calls without dumping large payloads."""

    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        method_name = func.__name__
        logger.info("=" * 80)
        logger.info("Calling tool: %s", method_name)

        if kwargs:
            try:
                params_str = json.dumps(kwargs, ensure_ascii=False, indent=2)
            except (TypeError, ValueError):
                params_str = str(kwargs)
            logger.info("Params:\n%s", params_str)
        else:
            logger.info("Params: <none>")

        try:
            result = func(*args, **kwargs)
            logger.info("Status: SUCCESS")
            if isinstance(result, dict):
                summary = {
                    key: value
                    if not isinstance(value, (list, dict))
                    else f"<{type(value).__name__} with {len(value)} items>"
                    for key, value in list(result.items())[:6]
                }
                logger.info("Result summary: %s", json.dumps(summary, ensure_ascii=False))
            else:
                logger.info("Result: %s", result)
            logger.info("=" * 80)
            return result
        except Exception as exc:
            logger.exception("Status: ERROR, message: %s", exc)
            logger.info("=" * 80)
            raise

    return wrapper


def parse_time_or_default(
    time_str: Optional[str],
    default_offset_hours: int = 0,
) -> datetime:
    """Parse a time string, falling back to now + offset."""

    if time_str:
        return datetime.strptime(time_str, "%Y-%m-%d %H:%M:%S")
    return datetime.now() + timedelta(hours=default_offset_hours)


def parse_interval_seconds(interval: str) -> int:
    """Parse intervals such as 30s, 1m, 5m, 1h."""

    normalized = interval.strip().lower()
    if not normalized:
        raise ValueError("interval cannot be empty")

    unit = normalized[-1]
    if unit not in {"s", "m", "h"}:
        raise ValueError("interval must end with s, m, or h")

    try:
        amount = int(normalized[:-1])
    except ValueError as exc:
        raise ValueError(f"invalid interval: {interval}") from exc

    if amount <= 0:
        raise ValueError("interval must be greater than zero")

    if unit == "s":
        return amount
    if unit == "m":
        return amount * 60
    return amount * 3600


def percentile(values: List[float], ratio: float) -> float:
    """Return a simple percentile without external dependencies."""

    if not values:
        return 0.0

    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int(round((len(ordered) - 1) * ratio))))
    return ordered[index]


def bytes_to_mb(value: int) -> float:
    return round(value / 1024 / 1024, 2)


def bytes_to_gb(value: int) -> float:
    return round(value / 1024 / 1024 / 1024, 2)


def normalize_query(value: str) -> str:
    return value.strip().lower()


def basename_or_empty(path: Optional[str]) -> str:
    if not path:
        return ""
    return os.path.basename(path)


def matches_query(query: str, candidates: Iterable[Optional[str]]) -> bool:
    query_normalized = normalize_query(query)
    if not query_normalized:
        return False

    exact_candidates = {
        normalize_query(candidate)
        for candidate in candidates
        if candidate and normalize_query(candidate)
    }
    if query_normalized in exact_candidates:
        return True

    for candidate in candidates:
        if candidate and query_normalized in normalize_query(candidate):
            return True
    return False


def safe_process_info(process: psutil.Process) -> Dict[str, Any]:
    """Return a serializable process snapshot."""

    try:
        memory_info = process.memory_info()
        exe = process.exe()
        cmdline = process.cmdline()
        status = process.status()
        username = process.username()
        create_time = datetime.fromtimestamp(process.create_time()).strftime(
            "%Y-%m-%d %H:%M:%S"
        )
        return {
            "pid": process.pid,
            "name": process.name(),
            "exe": exe,
            "exe_name": basename_or_empty(exe),
            "cmdline": cmdline,
            "status": status,
            "username": username,
            "create_time": create_time,
            "rss_mb": bytes_to_mb(memory_info.rss),
            "vms_mb": bytes_to_mb(memory_info.vms),
        }
    except (psutil.NoSuchProcess, psutil.AccessDenied, OSError):
        fallback: Dict[str, Any] = {"pid": process.pid, "status": "unavailable"}
        try:
            fallback["name"] = process.name()
        except (psutil.NoSuchProcess, psutil.AccessDenied, OSError):
            pass
        return fallback


def get_process_by_pid(pid: int) -> Optional[psutil.Process]:
    try:
        return psutil.Process(pid)
    except (psutil.NoSuchProcess, psutil.AccessDenied, ValueError):
        return None


def process_match_level(query: str, process_info: Dict[str, Any]) -> int:
    """Return a match strength for a process query."""

    normalized_query = normalize_query(query)
    if not normalized_query:
        return 0

    pid_text = str(process_info.get("pid", ""))
    name = normalize_query(process_info.get("name") or "")
    exe = normalize_query(process_info.get("exe") or "")
    exe_name = normalize_query(basename_or_empty(process_info.get("exe")))
    cmdline = normalize_query(" ".join(process_info.get("cmdline") or []))

    if normalized_query == pid_text:
        return 5
    if normalized_query in {name, exe, exe_name}:
        return 4
    if normalized_query in name or normalized_query in exe or normalized_query in exe_name:
        return 3
    if normalized_query in cmdline:
        return 1
    return 0


def iter_matching_processes(query: str) -> List[psutil.Process]:
    """Resolve a query to one or more local processes."""

    matches: List[tuple[int, psutil.Process]] = []
    for process in psutil.process_iter(["pid", "name", "exe", "cmdline"]):
        match_level = process_match_level(query, process.info)
        if match_level > 0:
            matches.append((match_level, process))

    if not matches:
        return []

    highest_level = max(level for level, _ in matches)
    return [process for level, process in matches if level == highest_level]


def find_service_matches(query: str) -> List[Dict[str, Any]]:
    """Resolve a query to matching Windows services when available."""

    if not hasattr(psutil, "win_service_iter"):
        return []

    matches: List[Dict[str, Any]] = []
    for service in psutil.win_service_iter():
        try:
            info = service.as_dict()
        except (psutil.NoSuchProcess, psutil.AccessDenied, OSError):
            continue

        candidates = [
            info.get("name"),
            info.get("display_name"),
            info.get("binpath"),
            basename_or_empty(info.get("binpath")),
        ]
        if matches_query(query, candidates):
            matches.append(info)

    return matches


def resolve_service_or_process(service_name: str) -> Dict[str, Any]:
    """Resolve a service name to running processes.

    Resolution order:
    1. Windows service exact/partial match with a running PID.
    2. Local process name / exe / cmdline match.
    """

    query = service_name.strip()
    if not query:
        raise ValueError("service_name cannot be empty")

    service_matches = find_service_matches(query)
    running_service_processes: List[psutil.Process] = []
    selected_service: Optional[Dict[str, Any]] = None

    for service_info in service_matches:
        pid = service_info.get("pid") or 0
        if pid:
            process = get_process_by_pid(int(pid))
            if process:
                running_service_processes.append(process)
                if selected_service is None:
                    selected_service = service_info

    if running_service_processes:
        return {
            "query": query,
            "resolution_type": "windows_service",
            "matched_service": selected_service,
            "matched_services": service_matches,
            "processes": running_service_processes,
        }

    process_matches = iter_matching_processes(query)
    if process_matches:
        return {
            "query": query,
            "resolution_type": "process_name",
            "matched_service": selected_service,
            "matched_services": service_matches,
            "processes": process_matches,
        }

    available_services = []
    for service_info in service_matches[:5]:
        display_name = service_info.get("display_name") or service_info.get("name")
        available_services.append(display_name)

    raise ValueError(
        "No running service or process matched "
        f"'{query}'. Try list_all_services() or query_process_list(). "
        f"Matched services without running PIDs: {available_services}"
    )


def build_sampling_plan(
    start_time: Optional[str],
    end_time: Optional[str],
    interval: str,
) -> Dict[str, Any]:
    """Create a bounded live sampling plan.

    The tool returns live samples only. Historical windows are accepted as hints
    so the agent API stays stable, but collection always happens "now".
    """

    interval_seconds = parse_interval_seconds(interval)
    requested_start = parse_time_or_default(start_time, default_offset_hours=-1)
    requested_end = parse_time_or_default(end_time, default_offset_hours=0)

    if requested_end < requested_start:
        raise ValueError("end_time cannot be earlier than start_time")

    requested_duration_seconds = int((requested_end - requested_start).total_seconds())
    explicit_time_range = bool(start_time and end_time)
    requested_points = (
        max(1, requested_duration_seconds // max(interval_seconds, 1) + 1)
        if explicit_time_range and requested_duration_seconds > 0
        else DEFAULT_SAMPLE_COUNT
    )

    sample_count = min(MAX_SAMPLE_COUNT, max(DEFAULT_SAMPLE_COUNT, requested_points))
    sleep_seconds = min(
        MAX_SAMPLE_INTERVAL_SECONDS,
        max(DEFAULT_SAMPLE_INTERVAL_SECONDS, float(interval_seconds)),
    )

    return {
        "requested_start": requested_start.strftime("%Y-%m-%d %H:%M:%S"),
        "requested_end": requested_end.strftime("%Y-%m-%d %H:%M:%S"),
        "requested_interval": interval,
        "sample_count": sample_count,
        "sleep_seconds": sleep_seconds,
        "collection_mode": "live_process_sampling",
        "note": (
            "This local monitor returns live samples from the current running "
            "processes. Historical ranges are treated as sampling hints unless "
            "a time-series backend is configured separately."
        ),
    }


def collect_live_samples(
    processes: List[psutil.Process],
    sample_count: int,
    sleep_seconds: float,
) -> List[Dict[str, Any]]:
    """Collect live CPU and memory samples for one or more processes."""

    cpu_count = max(psutil.cpu_count(logical=True) or 1, 1)
    total_memory = psutil.virtual_memory().total

    for process in processes:
        try:
            process.cpu_percent(interval=None)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue

    samples: List[Dict[str, Any]] = []
    for index in range(sample_count):
        if index > 0:
            time.sleep(sleep_seconds)

        cpu_percent_total = 0.0
        rss_total = 0
        vms_total = 0
        active_processes: List[Dict[str, Any]] = []

        for process in processes:
            try:
                cpu_percent_total += process.cpu_percent(interval=None)
                memory_info = process.memory_info()
                rss_total += memory_info.rss
                vms_total += memory_info.vms
                active_processes.append(
                    {
                        "pid": process.pid,
                        "name": process.name(),
                        "status": process.status(),
                    }
                )
            except (psutil.NoSuchProcess, psutil.AccessDenied, OSError):
                continue

        service_cpu_percent = round(min(100.0, cpu_percent_total / cpu_count), 2)
        memory_percent = round((rss_total / total_memory) * 100, 2) if total_memory else 0.0
        samples.append(
            {
                "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "cpu_percent": service_cpu_percent,
                "raw_cpu_percent": round(cpu_percent_total, 2),
                "memory_percent": memory_percent,
                "rss_mb": bytes_to_mb(rss_total),
                "rss_gb": bytes_to_gb(rss_total),
                "vms_mb": bytes_to_mb(vms_total),
                "process_count": len(active_processes),
                "processes": active_processes,
            }
        )

    return samples


def build_metric_summary(values: List[float]) -> Dict[str, Any]:
    if not values:
        return {}

    return {
        "avg": round(sum(values) / len(values), 2),
        "max": round(max(values), 2),
        "min": round(min(values), 2),
        "p95": round(percentile(values, 0.95), 2),
        "sample_count": len(values),
    }


def build_resolution_context(resolution: Dict[str, Any]) -> Dict[str, Any]:
    matched_service = resolution.get("matched_service")
    processes = resolution.get("processes", [])
    return {
        "query": resolution.get("query"),
        "resolution_type": resolution.get("resolution_type"),
        "matched_service": matched_service,
        "processes": [safe_process_info(process) for process in processes],
    }


@mcp.tool()
@log_tool_call
def list_all_services(limit: int = 100, include_stopped: bool = False) -> Dict[str, Any]:
    """List local Windows services when available."""

    if limit <= 0:
        raise ValueError("limit must be greater than zero")

    if not hasattr(psutil, "win_service_iter"):
        return {
            "services": [],
            "count": 0,
            "message": "Windows service enumeration is not available on this platform.",
        }

    services: List[Dict[str, Any]] = []
    for service in psutil.win_service_iter():
        try:
            info = service.as_dict()
        except (psutil.NoSuchProcess, psutil.AccessDenied, OSError):
            continue

        if not include_stopped and info.get("status") != "running":
            continue

        pid = info.get("pid") or 0
        services.append(
            {
                "name": info.get("name"),
                "display_name": info.get("display_name"),
                "status": info.get("status"),
                "start_type": info.get("start_type"),
                "username": info.get("username"),
                "pid": pid,
                "binpath": info.get("binpath"),
            }
        )

        if len(services) >= limit:
            break

    return {
        "services": services,
        "count": len(services),
        "include_stopped": include_stopped,
    }


@mcp.tool()
@log_tool_call
def query_process_list(keyword: Optional[str] = None, limit: int = 20) -> Dict[str, Any]:
    """List local processes and optionally filter by keyword."""

    if limit <= 0:
        raise ValueError("limit must be greater than zero")

    processes: List[tuple[int, Dict[str, Any]]] = []
    for process in psutil.process_iter(["pid", "name", "exe", "cmdline", "memory_info"]):
        try:
            info = process.info
            match_level = process_match_level(keyword, info) if keyword else 0
            if keyword and match_level <= 0:
                continue

            memory_info = info.get("memory_info")
            rss_bytes = memory_info.rss if memory_info else 0
            processes.append(
                (
                    match_level,
                    {
                    "pid": info.get("pid"),
                    "name": info.get("name"),
                    "exe": info.get("exe"),
                    "cmdline": info.get("cmdline") or [],
                    "rss_mb": bytes_to_mb(rss_bytes),
                    },
                )
            )
        except (psutil.NoSuchProcess, psutil.AccessDenied, OSError):
            continue

    if keyword and processes:
        highest_level = max(level for level, _ in processes)
        processes = [item for item in processes if item[0] == highest_level]

    processes.sort(key=lambda item: item[1]["rss_mb"], reverse=True)
    process_rows = [item[1] for item in processes[:limit]]
    return {
        "processes": process_rows,
        "count": len(process_rows),
        "keyword": keyword,
    }


@mcp.tool()
@log_tool_call
def get_service_info(service_name: str) -> Dict[str, Any]:
    """Resolve a service or process and return detailed metadata."""

    resolution = resolve_service_or_process(service_name)
    return {
        "service_name": service_name,
        "resolution": build_resolution_context(resolution),
    }


@mcp.tool()
@log_tool_call
def query_cpu_metrics(
    service_name: str,
    start_time: Optional[str] = None,
    end_time: Optional[str] = None,
    interval: str = "1m",
) -> Dict[str, Any]:
    """Collect live CPU samples for a local service/process."""

    resolution = resolve_service_or_process(service_name)
    sampling_plan = build_sampling_plan(start_time, end_time, interval)
    samples = collect_live_samples(
        resolution["processes"],
        sample_count=sampling_plan["sample_count"],
        sleep_seconds=sampling_plan["sleep_seconds"],
    )

    cpu_values = [sample["cpu_percent"] for sample in samples]
    statistics = build_metric_summary(cpu_values)
    spike_detected = statistics.get("max", 0.0) > CPU_ALERT_THRESHOLD

    return {
        "service_name": service_name,
        "metric_name": "cpu_usage_percent",
        "interval": interval,
        "data_points": [
            {
                "timestamp": sample["timestamp"],
                "value": sample["cpu_percent"],
                "raw_cpu_percent": sample["raw_cpu_percent"],
                "process_count": sample["process_count"],
                "processes": sample["processes"],
            }
            for sample in samples
        ],
        "statistics": {
            **statistics,
            "spike_detected": spike_detected,
        },
        "alert_info": {
            "triggered": spike_detected,
            "threshold": CPU_ALERT_THRESHOLD,
            "message": (
                f"CPU usage exceeded {CPU_ALERT_THRESHOLD}% during live sampling"
                if spike_detected
                else "CPU usage is within the expected range"
            ),
        },
        "resolution": build_resolution_context(resolution),
        "sampling": sampling_plan,
    }


@mcp.tool()
@log_tool_call
def query_memory_metrics(
    service_name: str,
    start_time: Optional[str] = None,
    end_time: Optional[str] = None,
    interval: str = "1m",
) -> Dict[str, Any]:
    """Collect live memory samples for a local service/process."""

    resolution = resolve_service_or_process(service_name)
    sampling_plan = build_sampling_plan(start_time, end_time, interval)
    samples = collect_live_samples(
        resolution["processes"],
        sample_count=sampling_plan["sample_count"],
        sleep_seconds=sampling_plan["sleep_seconds"],
    )

    memory_values = [sample["memory_percent"] for sample in samples]
    rss_values = [sample["rss_gb"] for sample in samples]
    statistics = build_metric_summary(memory_values)
    memory_pressure = statistics.get("max", 0.0) > MEMORY_ALERT_THRESHOLD
    total_gb = bytes_to_gb(psutil.virtual_memory().total)

    return {
        "service_name": service_name,
        "metric_name": "memory_usage_percent",
        "interval": interval,
        "data_points": [
            {
                "timestamp": sample["timestamp"],
                "value": sample["memory_percent"],
                "used_gb": sample["rss_gb"],
                "used_mb": sample["rss_mb"],
                "total_gb": total_gb,
                "process_count": sample["process_count"],
                "processes": sample["processes"],
            }
            for sample in samples
        ],
        "statistics": {
            **statistics,
            "max_used_gb": round(max(rss_values), 2) if rss_values else 0.0,
            "memory_pressure": memory_pressure,
        },
        "alert_info": {
            "triggered": memory_pressure,
            "threshold": MEMORY_ALERT_THRESHOLD,
            "message": (
                f"Memory usage exceeded {MEMORY_ALERT_THRESHOLD}% during live sampling"
                if memory_pressure
                else "Memory usage is within the expected range"
            ),
        },
        "resolution": build_resolution_context(resolution),
        "sampling": sampling_plan,
    }


if __name__ == "__main__":
    mcp.run(transport="streamable-http", host="127.0.0.1", port=8004, path="/mcp")
