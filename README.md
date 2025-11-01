# Google Takeout Extractor

High-throughput parallel extractor for multiple large Google Takeout ZIP archives. Features a live console dashboard with CPU monitoring, resumable state management, automatic verification, and repair capabilities.

## Features

- **Parallel extraction** - Multi-threaded processing of multiple ZIP files simultaneously
- **Resumable operations** - Persistent state tracking allows safe interruption and continuation
- **Live dashboard** - Real-time progress monitoring with CPU usage and temperature display
- **Automatic verification** - Built-in integrity checking of extracted files
- **Repair capability** - Automatically re-extracts corrupted or missing files
- **Pause/resume controls** - Graceful pause and resume via control files
- **Detailed logging** - Comprehensive extraction and verification logs
- **Progress tracking** - Files history and recent extraction tracking
- **Flexible configuration** - Easily configurable paths and performance settings

## Requirements

- **Python 3.7+** (uses standard library only)
- **Sufficient disk space** for both ZIP files and extracted content
- **Operating Systems**: Windows, macOS, Linux

## Installation

1. Clone or download this repository:
   ```bash
   git clone https://github.com/yourusername/google-takeout-extractor.git
   cd google-takeout-extractor
   ```

2. Copy the configuration template:
   ```bash
   cp config.example.py config.py
   ```

3. Edit `config.py` and set your paths:
   ```python
   SRC = "/path/to/your/takeout/zips"
   OUT = "/path/to/your/output"
   PROCESSED = "/path/to/your/processed"
   TOOLS_DIR = "/path/to/your/tools"
   ```

## Configuration

Edit `config.py` to customize:

### Core Paths
- `SRC` - Directory containing Google Takeout ZIP files (e.g., takeout-*.zip)
- `OUT` - Directory where files will be extracted
- `PROCESSED` - Directory where completed ZIPs will be moved
- `TOOLS_DIR` - Directory for state files, logs, and control files

### Performance Tuning
- `MAX_WORKERS` - Number of concurrent extraction threads
  - HDD: 2-4 workers
  - SATA SSD: 4-8 workers
  - NVMe SSD: 6-16 workers
- `CHUNK` - Read/write buffer size (default: 1 MiB, increase to 8-16 MiB for SSDs)
- `LOG_INTERVAL` - Dashboard refresh rate in seconds
- `BAR_WIDTH` - Progress bar width in characters
- `RECENT_MAX` - Maximum number of recent files to track

## Usage

### Extract All ZIP Files

```bash
python takeout_extractor.py
```

The extractor will:
- Scan `SRC` for `takeout-*.zip` files
- Extract all files to `OUT`
- Move completed ZIPs to `PROCESSED`
- Track state in `takeout_state.json`
- Log operations to `extract.log`
- Display live progress dashboard

### Verify Extracted Files

```bash
python verify_all.py
```

Options:
- `--repair` - Automatically re-extract corrupted/missing files
- `--zip <filename>` - Verify a single ZIP file by name

Examples:
```bash
# Verify all processed ZIPs
python verify_all.py

# Verify and repair all
python verify_all.py --repair

# Verify single ZIP
python verify_all.py --zip takeout-20240101-001.zip
```

## Control Commands

### Pause Extraction
Create a `PAUSE` file in the TOOLS_DIR:
```bash
# Linux/macOS
touch /path/to/tools/PAUSE

# Windows PowerShell
New-Item -Path "C:\path\to\tools\PAUSE" -ItemType File
```

### Resume Extraction
Delete the `PAUSE` file:
```bash
# Linux/macOS
rm /path/to/tools/PAUSE

# Windows PowerShell
Remove-Item "C:\path\to\tools\PAUSE"
```

### Stop Extraction
Press `Ctrl+C` or send `SIGTERM`. The extractor will stop gracefully and save state.

## Dashboard

The live dashboard displays:
- **CPU Usage** - Overall CPU percentage and per-core usage (first 12 cores)
- **Temperature** - CPU temperature (average and maximum)
- **Progress** - ZIPs completed, files extracted, percentage complete
- **Data Transfer** - Bytes processed and transfer rate
- **Status** - Workers active, pause state

Dashboard files are written to `TOOLS_DIR`:
- `dashboard.txt` - Plain text dashboard
- `dashboard_ansi.txt` - ANSI colored dashboard for terminals
- `status.txt` - Current status line
- `status_ansi.txt` - ANSI colored status

## File Structure

After configuration, your directory structure will look like:

```
project/
├── takeout_extractor.py       # Main extraction script
├── verify_all.py               # Verification and repair utility
├── config.py                   # Your local configuration (not in git)
├── config.example.py           # Configuration template
├── README.md                   # This file
├── LICENSE                     # MIT License
├── .gitignore                  # Git ignore rules
└── planned/                    # Optional planned extraction lists

SRC/                            # Your ZIP files directory
├── takeout-*.zip               # Google Takeout ZIP files

OUT/                            # Extracted files directory
└── Takeout/                    # Extracted Google Takeout content

PROCESSED/                      # Completed ZIP files
└── takeout-*.zip               # Successfully processed ZIPs

TOOLS_DIR/                      # State and control files
├── takeout_state.json          # Extraction state
├── extract.log                 # Extraction log
├── files_history.log           # Complete file extraction history
├── files_recent.txt            # Recent files (last 200)
├── dashboard.txt               # Dashboard snapshot
├── status.txt                  # Status snapshot
├── zips_summary.txt            # ZIP processing summary
└── planned/                    # Planned extraction lists
```

## State Management

The `takeout_state.json` file tracks:
- **processed** - Successfully extracted ZIPs with verification status
- **errors** - Failed extractions with error messages

Example:
```json
{
  "errors": {
    "takeout-20240115-001.zip": "[Errno 5] Input/output error"
  },
  "processed": {
    "takeout-20240101-001.zip": {
      "moved_to": "/path/to/processed/takeout-20240101-001.zip",
      "ts": 1704096000,
      "verified": true
    }
  }
}
```

## Troubleshooting

### Slow Performance
- **HDD**: Reduce `MAX_WORKERS` to 2-4
- **SSD/NVMe**: Increase `MAX_WORKERS` to 6-16 and `CHUNK` to 8-16 MiB

### Permission Errors
- Ensure you have read/write permissions for `SRC`, `OUT`, `PROCESSED`, and `TOOLS_DIR`
- On Linux/macOS, check file ownership and permissions

### Extraction Fails to Resume
- Check that `takeout_state.json` exists in `TOOLS_DIR`
- Verify the state file is valid JSON
- Check disk space availability

### CPU Temperature Issues
- Reduce `MAX_WORKERS` to decrease CPU load
- Ensure adequate cooling and ventilation
- The dashboard shows warnings when CPU temperature exceeds 80°C

### Verification Failures
- Run `verify_all.py --repair` to re-extract corrupted files
- Check original ZIP files for corruption
- Ensure sufficient disk space during extraction

## Contributing

Contributions are welcome! Please:
- Fork the repository
- Create a feature branch
- Submit a pull request

When reporting issues:
- Do NOT include real `takeout_state.json` or log files (may contain personal data)
- Provide configuration (with paths redacted)
- Include error messages and Python version

## License

MIT License - see [LICENSE](LICENSE) file for details.

Copyright (c) 2025

Permission is granted to use, copy, modify, and distribute this software with attribution.
