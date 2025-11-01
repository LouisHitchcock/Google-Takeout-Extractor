"""
Configuration template for Google Takeout Extractor.
Copy this file to config.py and set values for your environment.
"""

# ---------- PATHS / SETTINGS ----------
# SRC: Directory containing Google Takeout ZIP files (e.g., takeout-*.zip)
SRC = "/path/to/your/takeout/zips"

# OUT: Directory where extracted files will be written
OUT = "/path/to/your/output"

# PROCESSED: Directory where successfully processed ZIPs will be moved
PROCESSED = "/path/to/your/processed"

# TOOLS_DIR: Directory for state, logs, and control files
#            (Can be set to OUT if you prefer all files in one location)
TOOLS_DIR = "/path/to/your/tools"

# ---------- PERFORMANCE ----------
# MAX_WORKERS: Number of concurrent extraction threads
# Recommendations:
#   - HDD: 2-4 workers
#   - SATA SSD: 4-8 workers  
#   - NVMe SSD: 8-16 workers
MAX_WORKERS = 6

# CHUNK: Read/write buffer size in bytes
CHUNK = 1024 * 1024  # 1 MiB (increase to 8-16 MiB for SSDs)

# LOG_INTERVAL: Dashboard refresh rate in seconds
LOG_INTERVAL = 1.0

# BAR_WIDTH: Progress bar width in characters
BAR_WIDTH = 40

# RECENT_MAX: Maximum number of recent files to track
RECENT_MAX = 200
