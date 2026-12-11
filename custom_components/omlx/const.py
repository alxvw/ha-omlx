"""Constants for the oMLX integration."""

DOMAIN = "omlx"

CONF_HOST = "host"
CONF_PORT = "port"
CONF_API_KEY = "api_key"
CONF_USE_HTTPS = "use_https"
CONF_VERIFY_SSL = "verify_ssl"
CONF_UPDATE_INTERVAL = "update_interval"

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8000
DEFAULT_UPDATE_INTERVAL = 15

MIN_UPDATE_INTERVAL = 1
MAX_UPDATE_INTERVAL = 3600
STEP_UPDATE_INTERVAL = 1

STATS_PATH = "/admin/api/stats"
DEVICE_INFO_PATH = "/admin/api/device-info"
MODELS_PATH = "/admin/api/models"
REQUEST_TIMEOUT = 10

# All-time stats change slowly; refresh them at most this often (seconds)
# instead of on every poll, to halve request load on low-power hardware.
ALLTIME_REFRESH_INTERVAL = 300

# While the server is unreachable, probe at most this often (seconds),
# backing off exponentially from there up to the cap below.
UNREACHABLE_PROBE_INTERVAL = 60
UNREACHABLE_MAX_PROBE_INTERVAL = 1800
