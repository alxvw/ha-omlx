"""Constants for the oMLX integration."""

DOMAIN = "omlx"

CONF_HOST = "host"
CONF_PORT = "port"
CONF_API_KEY = "api_key"
CONF_USE_HTTPS = "use_https"
CONF_VERIFY_SSL = "verify_ssl"
CONF_CHAT_MODEL = "chat_model"
CONF_UPDATE_INTERVAL = "update_interval"
CONF_LOADED_UPDATE_INTERVAL = "loaded_update_interval"

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8000
MIN_TCP_PORT = 1
MAX_TCP_PORT = 65535
BINARY_UNIT_BASE = 1024
DEFAULT_UPDATE_INTERVAL = 15
DEFAULT_LOADED_UPDATE_INTERVAL = 5

MIN_UPDATE_INTERVAL = 1
MAX_UPDATE_INTERVAL = 3600
STEP_UPDATE_INTERVAL = 1

STATS_PATH = "/admin/api/stats"
DEVICE_INFO_PATH = "/admin/api/device-info"
MODELS_PATH = "/admin/api/models"
USAGE_PATH = "/admin/api/usage?range=today"
SETTINGS_PATH = "/admin/api/global-settings"
REQUEST_TIMEOUT = 10
# Admin actions (e.g. model reload) can legitimately take longer than a stats read.
ACTION_TIMEOUT = 30
# Chat completions include model load + generation time.
CHAT_TIMEOUT = 120

# All-time stats change slowly; refresh them at most this often (seconds)
# instead of on every poll, to halve request load on low-power hardware.
ALLTIME_REFRESH_INTERVAL = 300

# The models endpoint returns a large payload (full per-model details) and
# the discovered set changes rarely, so the count refreshes hourly.
MODELS_REFRESH_INTERVAL = 3600

# While the server is unreachable: for the first
# UNREACHABLE_GRACE_INTERVAL seconds, keep probing at the configured
# interval (but no faster than once per UNREACHABLE_PROBE_INTERVAL
# seconds); after that, double the probe interval per failure up to the
# cap below.
UNREACHABLE_GRACE_INTERVAL = 300
UNREACHABLE_PROBE_INTERVAL = 15
UNREACHABLE_MAX_PROBE_INTERVAL = 1800
