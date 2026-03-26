# POAS — Plane Overhead Alert System

Real-time aircraft tracking with a radar-style display, sound alerts, and desktop notifications. Built with GTK4 and the OpenSky Network API.

![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)
![Python: 3.10+](https://img.shields.io/badge/Python-3.10+-blue.svg)
![Platform: Linux](https://img.shields.io/badge/Platform-Linux-lightgrey.svg)

---

## Features

- **Radar display** — rotating sweep with aircraft trails and velocity vectors
- **Configurable alerts** — sound and desktop notification when aircraft enter your chosen radius
- **Route details** — origin and destination airports via FlightRadar24 (optional)
- **Location detection** — GeoClue2 GPS/WiFi positioning, IP geolocation fallback, or manual entry
- **API status indicators** — live feedback on OpenSky and FlightRadar24 availability
- **Credit monitoring** — colour-coded display of remaining OpenSky API credits

---

## Requirements

- Linux with GTK4 and libadwaita (GNOME 42+ or equivalent)
- Python 3.10 or newer
- An OpenSky Network account (free) — [opensky-network.org](https://opensky-network.org/)

Optional:
- GeoClue2 — for hardware GPS/WiFi positioning (usually pre-installed on GNOME)
- FlightRadarAPI — for route details (`pip install FlightRadarAPI --break-system-packages`)

---

## Installation

```bash
unzip poas-v1.0.zip
cd poas-v1.0
./install.sh
```

The installer handles system dependencies, Python packages, the `poas` command symlink, and desktop integration. Run as your normal user — it will ask for `sudo` only where needed.

To uninstall:

```bash
./uninstall.sh
```

### Manual installation

```bash
# System dependencies (Ubuntu/Debian)
sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 geoclue-2.0

# System dependencies (Fedora)
sudo dnf install python3-gobject gtk4 libadwaita geoclue2

# Python packages
pip install requests FlightRadarAPI --break-system-packages

# Install files
mkdir -p ~/apps
cp -r poas-v1.0 ~/apps/poas
chmod +x ~/apps/poas/poas_v1.0.py
sudo ln -s "$HOME/apps/poas/poas_v1.0.py" /usr/local/bin/poas

# Desktop integration
cp ~/apps/poas/poas.desktop ~/.local/share/applications/
update-desktop-database ~/.local/share/applications/
```

---

## Configuration

On first run, POAS will print the location of its config file and exit if credentials are missing. Edit `~/.config/poas/config.json`:

```json
{
  "opensky_client_id": "your-client-id",
  "opensky_client_secret": "your-client-secret",
  "default_latitude": 53.020846,
  "default_longitude": -1.333552
}
```

Credentials can also be entered and saved from within the app via the **Location and API** panel.

Get your API credentials from [opensky-network.org](https://opensky-network.org/) → My Profile → API.

---

## Usage

```bash
poas               # Normal mode (logs to ~/.local/state/poas/poas.log)
poas --verbose     # Also print log output to terminal
```

Or launch from your application menu — search for **POAS**.

### Radar radius
| Range | Use |
|-------|-----|
| 5–10 mi | Immediate vicinity |
| 10–20 mi | Normal use (default 10 mi) |
| 20–50 mi | Wider area scan |

### Update speed and API credits
| Speed | Interval | Daily API calls |
|-------|----------|-----------------|
| Slow  | 60s      | ~1,440 (well within free tier) |
| Normal | 30s     | ~2,880 (within free tier) |
| Fast  | 15s      | ~5,760 (exceeds free tier limit) |

The free authenticated tier allows 4,000 calls/day. The credit display in the top-right of the radar is colour-coded: green (slow), amber (normal), red (fast/at risk).

---

## Troubleshooting

**No aircraft showing**
- Check the API status indicators in the Location and API panel
- Try increasing the radar radius
- Run with `--verbose` and check the log output

**No route details**
- Install the optional library: `pip install FlightRadarAPI --break-system-packages`

**Location detection fails**
- Enable Location Services in your system settings (for GeoClue2)
- IP geolocation will be used as fallback automatically

**Logs**
```bash
tail -f ~/.local/state/poas/poas.log
```

---

## Files

| File | Purpose |
|------|---------|
| `poas_v1.0.py` | Main application |
| `cities.json` | 90 UK cities for radar display |
| `airports.json` | 333 worldwide airport codes |
| `poas.desktop` | Desktop integration |
| `install.sh` | Installation script |
| `uninstall.sh` | Uninstallation script |
| `LICENSE` | MIT License |

---

## Architecture

- **GTK4 / libadwaita** — UI
- **OpenSky Network** — aircraft state vectors (primary data source)
- **FlightRadar24** — route details (optional)
- **GeoClue2** — hardware location (optional)
- **Cairo** — radar rendering

---

## License

MIT — see [LICENSE](LICENSE) for details.
