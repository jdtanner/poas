#!/usr/bin/env python3
"""
Plane Overhead Alert System (POAS) - GNOME GUI Version

Version: 1.0
Released: March 2026

Features in v1.0:
- ✅ API status indicators (OpenSky + FlightRadar24)
- ✅ Real-time connection status display
- ✅ Visual feedback when services are down
- ✅ Clear error messages for troubleshooting

Requirements:
- cities.json and airports.json in same directory
- GTK4, libadwaita, Python 3.10+
- pip install requests FlightRadarAPI
- Optional: GeoClue2 for hardware location (auto-detected)
"""


import sys
import gi
gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
from gi.repository import Gtk, Adw, GLib, Gio, Gdk
import cairo
import math
import requests
import logging
import json
import os
import argparse
from datetime import datetime, timedelta, timezone
from threading import Thread, Lock
from concurrent.futures import ThreadPoolExecutor
from typing import Dict, List, Tuple, Optional

# Try to import FlightRadar24 (optional)
try:
    from FlightRadar24 import FlightRadar24API
    FLIGHTRADAR24_AVAILABLE = True
except ImportError:
    FLIGHTRADAR24_AVAILABLE = False
    FlightRadar24API = None
    logging.warning("FlightRadar24 library not available - route details will be limited")

# ===== LOGGING CONFIGURATION =====
# Logging will be configured in main() based on --verbose flag
# Default: File only (poas.log)
# Verbose: File + Console output

# ===== CONSTANTS =====

# API Configuration  
OPENSKY_ANON_DAILY_LIMIT = 400
OPENSKY_AUTH_DAILY_LIMIT = 4000
API_CREDITS_DISPLAY_THRESHOLD = 100

# Cache Configuration
CACHE_CLEANUP_INTERVAL_SECONDS = 600  # 10 minutes  
CACHE_ENTRY_TTL_MULTIPLIER = 3  # Cache for 3x update interval

# UI Configuration
RADAR_FONT_SIZE_LARGE = 16
RADAR_FONT_SIZE_MEDIUM = 12
RADAR_FONT_SIZE_SMALL = 10
NOTIFICATION_TIMEOUT_MS = 5000

# Radar Configuration
MAX_HISTORY_POSITIONS = 4

# OPT #9: Radar display constants (extracted magic numbers)
RADAR_MARGIN_PX = 40  # Margin around radar edge for labels
RADAR_AIRCRAFT_SIZE_NEARBY = 6  # Pixel radius for nearby aircraft
RADAR_AIRCRAFT_SIZE_DISTANT = 5  # Pixel radius for distant aircraft  
RADAR_AIRCRAFT_SIZE_TRAIL = 2  # Pixel radius for trail dots
RADAR_ARROW_SIZE_PX = 6  # Arrowhead size in pixels
RADAR_ARROW_ANGLE_DEG = 25  # Arrowhead angle in degrees
RADAR_TRAIL_POSITIONS_SHOW = 3  # Number of trail positions to display
RADAR_LABEL_OFFSET_X = 10  # X offset for callsign labels
RADAR_LABEL_OFFSET_Y = 4  # Y offset for callsign labels
RADAR_CENTER_MARKER_SIZE = 5  # Center location marker radius
RADAR_CENTER_MARKER_AIRPORT = 8  # Airport runway cross size

# Sound configuration
SOUND_FILE_PATH = '/usr/share/sounds/freedesktop/stereo/message.oga'
SOUND_COMMAND = 'paplay'
SOUND_TIMEOUT_SECONDS = 5

# OPT #5: Format string constants
FORMAT_ALTITUDE = "{:,.0f}ft"
FORMAT_SPEED = "{:,.0f} kts"
FORMAT_DISTANCE = "{:.1f} mi"
FORMAT_UNKNOWN = "Unknown"



# ===== CONFIGURATION CONSTANTS =====
# Get the directory where this script is ACTUALLY located (resolve symlinks)
SCRIPT_DIR = os.path.dirname(os.path.realpath(__file__))

# XDG Base Directory specification paths
XDG_CONFIG_HOME = os.path.expanduser(os.environ.get('XDG_CONFIG_HOME', '~/.config'))
XDG_DATA_HOME = os.path.expanduser(os.environ.get('XDG_DATA_HOME', '~/.local/share'))
XDG_STATE_HOME = os.path.expanduser(os.environ.get('XDG_STATE_HOME', '~/.local/state'))

# Application directories following XDG conventions
CONFIG_DIR = os.path.join(XDG_CONFIG_HOME, 'poas')
DATA_DIR = os.path.join(XDG_DATA_HOME, 'poas')
STATE_DIR = os.path.join(XDG_STATE_HOME, 'poas')

# Ensure directories exist
os.makedirs(CONFIG_DIR, exist_ok=True)
os.makedirs(DATA_DIR, exist_ok=True)
os.makedirs(STATE_DIR, exist_ok=True)

# Configuration file for API credentials and persistent state
CONFIG_FILE = os.path.join(CONFIG_DIR, 'config.json')

# Log file location (in state directory per XDG)
LOG_FILE = os.path.join(STATE_DIR, 'poas.log')

# Data files - try multiple locations in order:
# 1. Script directory (development/portable install)
# 2. User data directory (user install)
# 3. System data directory (system install)
def find_data_file(filename):
    """Find a data file in order of preference."""
    search_paths = [
        SCRIPT_DIR,  # Same directory as script
        DATA_DIR,  # User data directory
        '/usr/share/poas',  # System data directory
        '/usr/local/share/poas',  # Local system data directory
    ]
    
    logging.debug(f"Searching for {filename} in:")
    for path in search_paths:
        filepath = os.path.join(path, filename)
        logging.debug(f"  Checking: {filepath}")
        if os.path.exists(filepath):
            logging.debug(f"  ✓ Found at: {filepath}")
            return filepath
        else:
            logging.debug(f"  ✗ Not found")
    
    # If not found, return script directory path (will fail with helpful error)
    logging.error(f"  {filename} not found in any location!")
    return os.path.join(SCRIPT_DIR, filename)

# Default configuration (used if config file doesn't exist)
DEFAULT_CONFIG = {
    'opensky_client_id': '',
    'opensky_client_secret': '',
    'api_credits_reset': None,
    'default_latitude': 53.020846,  # Nottingham, UK
    'default_longitude': -1.333552
}


# Module-level location variables (set from config at startup)
MY_LATITUDE = 53.020846
MY_LONGITUDE = -1.333552
OPENSKY_CLIENT_ID = ''
OPENSKY_CLIENT_SECRET = ''



# Preset locations for quick selection
PRESET_LOCATIONS = {
    "Default Location": (53.020846, -1.333552),
    "Manchester Airport": (53.3537, -2.2750),
    "East Midlands Airport": (52.8311, -1.3278),
    "Birmingham Airport": (52.4539, -1.7480),
}

# Radar and alert configuration
ALERT_RADIUS_MILES = 3  # Distance within which to trigger alerts
DEFAULT_CHECK_INTERVAL = 30  # Seconds between data updates (default)
FETCH_FLIGHT_DETAILS = True  # Whether to fetch detailed flight information
RADAR_RADIUS_MILES = 10  # Default radar display radius
SOUND_ALERTS = True  # Whether to play sounds for new aircraft

# History tracking configuration (defined in CONSTANTS section above)

# UK Cities loaded from cities.json
_cities_cache: Optional[Dict] = None

def get_uk_cities() -> Dict:
    """
    Lazy-load UK cities from cities.json file.
    
    Returns:
        Dict: Dictionary of city data {name: [lat, lon, population, is_capital]}
    """
    global _cities_cache
    
    if _cities_cache is None:
        try:
            cities_file = find_data_file('cities.json')
            with open(cities_file, 'r') as f:
                _cities_cache = json.load(f)
            # Count only actual cities (exclude metadata keys starting with _)
            city_count = sum(1 for key in _cities_cache.keys() if not key.startswith('_'))
            logging.info(f"Loaded {city_count} cities from {cities_file}")
        except FileNotFoundError:
            logging.error(f"cities.json not found in any search path - cities will not be displayed")
            logging.error(f"Searched: {SCRIPT_DIR}, {DATA_DIR}, /usr/share/poas, /usr/local/share/poas")
            _cities_cache = {}
        except json.JSONDecodeError as e:
            logging.error(f"Invalid cities.json: {e}")
            _cities_cache = {}
    
    return _cities_cache





# ===== GLOBAL STATE =====
# OAuth token management for OpenSky Network API
oauth_token = {
    'access_token': None,  # Current access token
    'expires_at': None  # Token expiration time
}

# FlightRadar24 API instance (only if available)
fr_api = FlightRadar24API() if FLIGHTRADAR24_AVAILABLE else None

# Thread-safe lock for accessing shared plane data
data_lock = Lock()

# Main data storage dictionary
plane_data = {
    'all_planes': [],  # All planes within radar range
    'nearby_planes': [],  # Planes within alert radius
    'plane_history': {},  # Historical positions for trail display
    'last_update': None,  # Timestamp of last data update
    'alerted_planes': set(),  # Set of callsigns that have triggered alerts
    'api_credits': None,  # Remaining API credits
    'api_credits_reset': None,  # Unix timestamp when credits reset
    'status_message': 'Initializing...',  # Status message for display
    'check_interval': DEFAULT_CHECK_INTERVAL,  # Current update interval
    'current_location_name': 'Default Location',  # Name of current location
    'flight_details_cache': {},  # Cache for flight details to reduce API calls
    
    # API status tracking
    'opensky_status': 'connecting',  # 'ok', 'down', 'no_credentials', 'connecting'
    'opensky_last_success': None,  # datetime of last successful fetch
    'opensky_error': None,  # Last error message
    'flightradar_status': 'ok' if FLIGHTRADAR24_AVAILABLE else 'unavailable',  # Set on startup
    'flightradar_last_success': None,  # datetime of last successful fetch
    'flightradar_error': None if FLIGHTRADAR24_AVAILABLE else 'Library not installed',  # Set on startup
}

# ===== AUTHENTICATION FUNCTIONS =====

def load_config() -> Dict:
    """
    Load configuration from disk (API credentials and state).
    
    Creates default config file if it doesn't exist.
    
    Returns:
        dict: Loaded configuration
    """
    try:
        if os.path.exists(CONFIG_FILE):
            with open(CONFIG_FILE, 'r') as f:
                config = json.load(f)
                logging.info(f"Loaded config from {CONFIG_FILE}")
                return config
        else:
            # First run - create default config file
            logging.info(f"Creating default config at {CONFIG_FILE}")
            save_config(DEFAULT_CONFIG)
            return DEFAULT_CONFIG.copy()
    except Exception as e:
        logging.error(f"Failed to load config: {e}")
        return DEFAULT_CONFIG.copy()

def save_config(config: Dict) -> None:
    """
    Save configuration to disk.
    
    Args:
        config: Dictionary containing configuration to save
    """
    try:
        with open(CONFIG_FILE, 'w') as f:
            json.dump(config, f, indent=2)
        logging.debug(f"Saved config to {CONFIG_FILE}")
    except Exception as e:
        logging.error(f"Failed to save config: {e}")

def save_state():
    """
    Save current state to config file (convenience wrapper).
    
    Updates only the api_credits_reset field without affecting credentials.
    """
    try:
        # Load existing config
        config = load_config()
        
        # Update only the state fields
        config['api_credits_reset'] = plane_data.get('api_credits_reset')
        
        # Save back
        save_config(config)
    except Exception as e:
        logging.error(f"Failed to save state: {e}")

def get_oauth_token():
    """
    Get or refresh OAuth2 access token for OpenSky Network API.
    
    Implements token caching to avoid unnecessary authentication requests.
    Tokens are refreshed automatically when they expire or are close to expiring.
    
    Returns:
        str: Valid access token, or None if authentication fails
    """
    # Check credentials first
    if not OPENSKY_CLIENT_ID or not OPENSKY_CLIENT_SECRET:
        logging.warning("❌ OpenSky credentials not configured")
        with data_lock:
            plane_data['opensky_status'] = 'no_credentials'
            plane_data['opensky_error'] = 'API credentials not configured'
        return None
    
    # Check if we have a valid cached token
    if oauth_token['access_token'] and oauth_token['expires_at']:
        # Refresh 5 minutes before expiry to avoid edge cases
        if datetime.now() < oauth_token['expires_at'] - timedelta(minutes=5):
            logging.debug(f"Using cached OAuth token (expires: {oauth_token['expires_at']})")
            return oauth_token['access_token']
    
    logging.info("Requesting new OAuth token from OpenSky Network...")
    logging.debug(f"Client ID: {OPENSKY_CLIENT_ID}")
    
    try:
        # Request new token from OpenSky Network OAuth server
        response = requests.post(
            "https://auth.opensky-network.org/auth/realms/opensky-network/protocol/openid-connect/token",
            headers={'Content-Type': 'application/x-www-form-urlencoded'},
            data={
                'grant_type': 'client_credentials',
                'client_id': OPENSKY_CLIENT_ID,
                'client_secret': OPENSKY_CLIENT_SECRET
            },
            timeout=10
        )
        response.raise_for_status()
        
        # Parse response and cache token
        token_data = response.json()
        oauth_token['access_token'] = token_data['access_token']
        oauth_token['expires_at'] = datetime.now() + timedelta(
            seconds=token_data.get('expires_in', 1800)
        )
        
        logging.info(f"✅ OAuth token received (expires in {token_data.get('expires_in', 1800)}s)")
        return oauth_token['access_token']
    except requests.exceptions.ConnectionError as e:
        logging.error(f"❌ OAuth connection error: {e}")
        with data_lock:
            plane_data['opensky_status'] = 'down'
            plane_data['opensky_error'] = 'Connection failed - OpenSky may be down'
        return None
    except requests.exceptions.Timeout:
        logging.error("❌ OAuth timeout - OpenSky authentication server not responding")
        with data_lock:
            plane_data['opensky_status'] = 'down'
            plane_data['opensky_error'] = 'Connection timeout'
        return None
    except Exception as e:
        logging.error(f"❌ OAuth token error: {e}")
        with data_lock:
            plane_data['opensky_status'] = 'down'
            plane_data['opensky_error'] = f'Authentication failed: {str(e)[:50]}'
        return None

# ===== UTILITY FUNCTIONS =====

def get_distance_miles(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """
    Calculate great-circle distance between two points using Haversine formula.
    
    Args:
        lat1: Latitude of first point in decimal degrees
        lon1: Longitude of first point in decimal degrees
        lat2: Latitude of second point in decimal degrees
        lon2: Longitude of second point in decimal degrees
    
    Returns:
        float: Distance in miles
    """
    R = 3959  # Earth's radius in miles
    
    # Convert to radians
    lat1_rad = math.radians(lat1)
    lat2_rad = math.radians(lat2)
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    
    # Haversine formula
    a = (math.sin(dlat/2)**2 + 
         math.cos(lat1_rad) * math.cos(lat2_rad) * math.sin(dlon/2)**2)
    c = 2 * math.asin(math.sqrt(a))
    
    return R * c

def meters_to_feet(meters: Optional[float]) -> Optional[float]:
    """
    Convert meters to feet.
    
    Args:
        meters: Distance in meters (can be None)
    
    Returns:
        float: Distance in feet, or None if input is None
    """
    return meters * 3.28084 if meters else None


def validate_coordinates(lat: float, lon: float) -> bool:
    """
    Validate latitude and longitude values.
    
    Args:
        lat: Latitude in decimal degrees
        lon: Longitude in decimal degrees
    
    Returns:
        bool: True if valid
    
    Raises:
        ValueError: If coordinates are out of valid range
    """
    if not isinstance(lat, (int, float)) or not isinstance(lon, (int, float)):
        raise ValueError(f"Coordinates must be numeric: lat={lat}, lon={lon}")
    
    import math
    if math.isnan(lat) or math.isnan(lon) or math.isinf(lat) or math.isinf(lon):
        raise ValueError(f"Coordinates cannot be NaN or infinite: lat={lat}, lon={lon}")
    
    if not (-90 <= lat <= 90):
        raise ValueError(f"Invalid latitude: {lat}. Must be between -90 and 90.")
    
    if not (-180 <= lon <= 180):
        raise ValueError(f"Invalid longitude: {lon}. Must be between -180 and 180.")
    
    return True

# ===== DATA FETCHING FUNCTIONS =====

def get_nearby_planes(radar_radius: float) -> Optional[Dict]:
    """
    Fetch aircraft data from OpenSky Network API within specified radius.
    
    Args:
        radar_radius: Search radius in miles
    
    Returns:
        dict: JSON response from API containing aircraft states, or None on error
    """
    token = get_oauth_token()
    if not token:
        logging.warning("No OAuth token available, cannot fetch aircraft data")
        return None
    
    # Calculate bounding box for API request
    # Approximate: 1 degree latitude ≈ 69 miles
    lat_delta = radar_radius / 69.0
    # Longitude degrees vary with latitude (smaller near poles)
    cos_lat = math.cos(math.radians(MY_LATITUDE))
    lon_delta = radar_radius / (69.0 * max(abs(cos_lat), 0.01))
    
    # Build API URL with bounding box
    url = (f"https://opensky-network.org/api/states/all?"
           f"lamin={MY_LATITUDE-lat_delta}&lomin={MY_LONGITUDE-lon_delta}&"
           f"lamax={MY_LATITUDE+lat_delta}&lomax={MY_LONGITUDE+lon_delta}")
    
    logging.info(f"📍 Your location: {MY_LATITUDE:.4f}, {MY_LONGITUDE:.4f}")
    logging.debug(f"Fetching aircraft from OpenSky (radius: {radar_radius} miles)")
    logging.debug(f"Bounding box: lat {MY_LATITUDE-lat_delta:.2f} to {MY_LATITUDE+lat_delta:.2f}, lon {MY_LONGITUDE-lon_delta:.2f} to {MY_LONGITUDE+lon_delta:.2f}")
    logging.debug(f"Full URL: {url}")
    
    try:
        # Set status to connecting
        with data_lock:
            plane_data['opensky_status'] = 'connecting'
        
        logging.debug(f"Sending request to OpenSky API...")
        response = requests.get(
            url,
            headers={'Authorization': f'Bearer {token}'},
            timeout=15
        )
        
        # Extract and store API rate limit information
        if 'X-Rate-Limit-Remaining' in response.headers:
            new_credits = int(response.headers['X-Rate-Limit-Remaining'])
            
            with data_lock:
                old_credits = plane_data.get('api_credits')
                # Ensure old_credits is a number (handle None case)
                if old_credits is None:
                    old_credits = 0
                
                plane_data['api_credits'] = new_credits
                
                # Check if stored reset time is in the past
                current_time = datetime.now(timezone.utc).timestamp()
                stored_reset = plane_data.get('api_credits_reset')
                
                # Detect credit reset scenarios:
                # 1. Credits jumped significantly (active detection during running app)
                # 2. Credits are near max AND stored reset time is in the past (app restarted after reset)
                # 3. Credits are near max AND no stored reset time (first run after reset)
                # 4. Credits are near max AND stored reset time is unreasonably short (< 12 hours)
                
                needs_reset_update = False
                
                if old_credits > 0 and new_credits > old_credits + 100:
                    # Scenario 1: Active reset detection
                    needs_reset_update = True
                    logging.info(f"Credit reset detected! Credits jumped from {old_credits} to {new_credits}")
                elif new_credits >= OPENSKY_AUTH_DAILY_LIMIT - 100:
                    # Credits are near maximum (within 100 of 4000)
                    if stored_reset and current_time > stored_reset:
                        # Scenario 2: Timer expired but we're at max credits = reset already happened
                        needs_reset_update = True
                        logging.info(f"Credit reset occurred while app was stopped (credits: {new_credits})")
                    elif stored_reset and (stored_reset - current_time) < 43200:
                        # Scenario 4: Timer shows < 12 hours but credits are near max
                        # This indicates a stale timer that wasn't properly updated
                        needs_reset_update = True
                        hours_remaining = (stored_reset - current_time) / 3600
                        logging.info(f"Correcting unreasonably short timer ({hours_remaining:.1f}h) with high credits ({new_credits})")
                    elif not stored_reset:
                        # Scenario 3: First run with high credits
                        needs_reset_update = True
                        logging.info(f"Initial run with {new_credits} credits - setting 24h window")
                
                if needs_reset_update:
                    # Set reset time to 24h from now
                    reset_time = datetime.now(timezone.utc) + timedelta(hours=24)
                    plane_data['api_credits_reset'] = int(reset_time.timestamp())
                    logging.info(f"Credit window updated: expires at {reset_time.strftime('%Y-%m-%d %H:%M:%S')} UTC")
                    save_state()  # Persist to disk
        
        response.raise_for_status()
        
        # Parse JSON response with error handling
        try:
            result = response.json()
        except (ValueError, TypeError) as e:
            logging.error(f"❌ OpenSky returned invalid JSON: {e}")
            with data_lock:
                plane_data['opensky_status'] = 'down'
                plane_data['opensky_error'] = 'Invalid response format'
            return None
        
        # Handle None or invalid response
        if result is None or not isinstance(result, dict):
            logging.error(f"❌ OpenSky returned invalid response type: {type(result)}")
            with data_lock:
                plane_data['opensky_status'] = 'down'
                plane_data['opensky_error'] = 'Empty or invalid response'
            return None
        
        # Safely get aircraft count
        states = result.get('states')
        
        # Debug: Log the actual response structure
        logging.debug(f"Response keys: {list(result.keys())}")
        logging.debug(f"States value type: {type(states)}")
        logging.debug(f"States value: {states if states is None else f'list with {len(states)} items' if isinstance(states, list) else 'unexpected type'}")
        
        if states is None:
            num_aircraft = 0
            logging.warning("⚠️  OpenSky returned states=None (no aircraft in area)")
        elif not isinstance(states, list):
            num_aircraft = 0
            logging.warning(f"⚠️  OpenSky returned states as {type(states)} instead of list")
        elif len(states) == 0:
            num_aircraft = 0
            logging.info("OpenSky returned empty states list (no aircraft in area)")
        else:
            num_aircraft = len(states)
            logging.debug(f"Sample aircraft state (first): {states[0] if states else 'N/A'}")
        
        logging.info(f"✅ OpenSky API success: {num_aircraft} aircraft received")
        
        # Success! Update status
        with data_lock:
            plane_data['opensky_status'] = 'ok'
            plane_data['opensky_last_success'] = datetime.now()
            plane_data['opensky_error'] = None
        
        return result
    except requests.exceptions.ConnectionError as e:
        logging.error(f"❌ API connection error: {e}")
        with data_lock:
            plane_data['opensky_status'] = 'down'
            plane_data['opensky_error'] = 'Connection failed - OpenSky may be down'
        return None
    except requests.exceptions.Timeout:
        logging.error("❌ API timeout - OpenSky not responding")
        with data_lock:
            plane_data['opensky_status'] = 'down'
            plane_data['opensky_error'] = 'Request timeout'
        return None
    except requests.exceptions.HTTPError as e:
        status_code = e.response.status_code if hasattr(e, 'response') else 'unknown'
        logging.error(f"❌ API HTTP error: {status_code} - {e}")
        with data_lock:
            plane_data['opensky_status'] = 'down'
            plane_data['opensky_error'] = f'HTTP {status_code}'
        return None
    except Exception as e:
        logging.error(f"❌ API error: {e}")
        with data_lock:
            plane_data['opensky_status'] = 'down'
            plane_data['opensky_error'] = f'Error: {str(e)[:50]}'
        return None

_airports_cache: Optional[Dict] = None

def get_airport_name(airport_code: str) -> str:
    """
    Convert airport IATA/ICAO code to human-readable name.
    Lazy-loads from airports.json file.
    
    Args:
        airport_code: 3-4 letter airport code
    
    Returns:
        str: Full airport name, or original code if not found
    """
    global _airports_cache
    
    if not airport_code or len(airport_code) < 3:
        return airport_code
    
    # Lazy load airports from JSON
    if _airports_cache is None:
        try:
            airports_file = find_data_file('airports.json')
            with open(airports_file, 'r') as f:
                _airports_cache = json.load(f)
            # Count only actual airports (exclude metadata keys starting with _)
            airport_count = sum(1 for key in _airports_cache.keys() if not key.startswith('_'))
            logging.info(f"Loaded {airport_count} airports from {airports_file}")
        except FileNotFoundError:
            logging.error("airports.json not found in any search path")
            logging.error(f"Searched: {SCRIPT_DIR}, {DATA_DIR}, /usr/share/poas, /usr/local/share/poas")
            _airports_cache = {}
        except json.JSONDecodeError as e:
            logging.error(f"Invalid airports.json: {e}")
            _airports_cache = {}
    
    code_upper = airport_code.upper().strip()
    return _airports_cache.get(code_upper, airport_code)

def get_opensky_flight_info(callsign: str, icao24: str) -> Optional[Dict]:
    """
    Fetch flight route information from OpenSky Network flights API.
    
    Args:
        callsign: Aircraft callsign
        icao24: Aircraft ICAO24 address (hex identifier)
    
    Returns:
        dict: Flight details with 'origin' and 'destination' keys, or None
    """
    if not callsign or callsign == "Unknown":
        return None
    
    token = get_oauth_token()
    if not token:
        return None
    
    try:
        # Query for flights in the last 24 hours
        # Note: OpenSky has partition limits - longer periods may fail
        end_time = int(datetime.now().timestamp())
        begin_time = end_time - (1 * 24 * 3600)
        url = f"https://opensky-network.org/api/flights/aircraft?icao24={icao24.lower()}&begin={begin_time}&end={end_time}"
        
        logging.info(f"OpenSky flights URL for {callsign}: {url}")
        
        response = requests.get(
            url,
            headers={'Authorization': f'Bearer {token}'},
            timeout=10
        )
        
        logging.info(f"OpenSky flights response for {callsign}: Status={response.status_code}")
        
        if response.status_code != 200:
            logging.warning(f"OpenSky flights API error for {callsign}: {response.status_code}")
            return None
        
        flights = response.json()
        logging.info(f"OpenSky returned {len(flights) if flights else 0} flights for {callsign}")
        
        if not flights:
            return None
        
        # Try to find exact callsign match
        callsign_clean = callsign.strip().upper()
        matching_flight = None
        
        for flight in flights:
            flight_callsign = flight.get('callsign', '').strip().upper() if flight.get('callsign') else ''
            if flight_callsign == callsign_clean:
                matching_flight = flight
                logging.info(f"Found exact match for {callsign}")
                break
        
        # Fall back to most recent flight if no exact match
        if not matching_flight:
            matching_flight = flights[0]
            logging.info(f"No exact match for {callsign}, using most recent flight")
        
        # Extract origin and destination
        details = {}
        if matching_flight.get('estDepartureAirport'):
            details['origin'] = matching_flight['estDepartureAirport']
        if matching_flight.get('estArrivalAirport'):
            details['destination'] = matching_flight['estArrivalAirport']
        
        return details if details else None
        
    except Exception as e:
        logging.error(f"OpenSky exception for {callsign}: {e}", exc_info=True)
        return None

def get_flight_details(
    callsign: str, 
    icao24: Optional[str] = None, 
    lat: Optional[float] = None, 
    lon: Optional[float] = None, 
    radar_radius: float = 10
) -> Optional[Dict]:
    """
    Fetch comprehensive flight details from FlightRadar24.
    
    Args:
        callsign: Aircraft callsign
        icao24: Aircraft ICAO24 address
        lat: Aircraft latitude (for bounds calculation)
        lon: Aircraft longitude (for bounds calculation)
        radar_radius: Search radius in miles
    
    Returns:
        dict: Flight details including origin, destination, and aircraft type, or None
    """
    if not callsign or callsign == "Unknown":
        return None
    
    # Check if FlightRadar24 is available
    if not FLIGHTRADAR24_AVAILABLE or fr_api is None:
        with data_lock:
            plane_data['flightradar_status'] = 'unavailable'
            plane_data['flightradar_error'] = 'Library not installed'
        return None
    
    try:
        # Mark as fetching
        with data_lock:
            plane_data['flightradar_status'] = 'fetching'
        
        # Calculate bounds for FlightRadar24 search
        # get_bounds_by_point expects radius in metres; convert miles → metres
        radius_metres = radar_radius * 1609.34
        if lat and lon:
            bounds = fr_api.get_bounds_by_point(lat, lon, radius_metres)
        else:
            lat_delta = radar_radius / 69.0
            cos_lat = math.cos(math.radians(MY_LATITUDE))
            lon_delta = radar_radius / (69.0 * max(abs(cos_lat), 0.01))
            bounds = fr_api.get_bounds({
                "tl_y": MY_LATITUDE + lat_delta,
                "tl_x": MY_LONGITUDE - lon_delta,
                "br_y": MY_LATITUDE - lat_delta,
                "br_x": MY_LONGITUDE + lon_delta
            })
        
        # Get flights in the area
        flights = fr_api.get_flights(bounds=bounds)
        if not flights:
            logging.debug(f"FR24: No flights found in bounds for {callsign}")
            # No data but no error - mark as ok
            with data_lock:
                plane_data['flightradar_status'] = 'ok'
            return None
        
        # Find matching flight by callsign
        callsign_clean = callsign.strip().upper()
        flight = None
        
        for f in flights:
            if (hasattr(f, 'callsign') and f.callsign and 
                f.callsign.strip().upper() == callsign_clean):
                flight = f
                logging.debug(f"FR24: Found matching flight for {callsign}")
                break
        
        if not flight:
            logging.debug(f"FR24: No matching flight for {callsign}")
            # No match but API works - mark as ok
            with data_lock:
                plane_data['flightradar_status'] = 'ok'
            return None
        
        # Get detailed flight information
        details = {}
        flight_details = fr_api.get_flight_details(flight)
        
        if flight_details:
            # Extract origin airport
            if 'airport' in flight_details and 'origin' in flight_details['airport']:
                origin_data = flight_details['airport']['origin']
                if origin_data and 'code' in origin_data:
                    origin_code = (origin_data['code'].get('iata') or 
                                 origin_data['code'].get('icao'))
                    if origin_code:
                        details['origin'] = origin_code
            
            # Extract destination airport
            if 'airport' in flight_details and 'destination' in flight_details['airport']:
                dest_data = flight_details['airport']['destination']
                if dest_data and 'code' in dest_data:
                    dest_code = (dest_data['code'].get('iata') or 
                               dest_data['code'].get('icao'))
                    if dest_code:
                        details['destination'] = dest_code
            
            # Extract aircraft type
            if 'aircraft' in flight_details and 'model' in flight_details['aircraft']:
                details['aircraft'] = flight_details['aircraft']['model'].get('text', '')
        
        # Success!
        with data_lock:
            plane_data['flightradar_status'] = 'ok'
            plane_data['flightradar_last_success'] = datetime.now()
            plane_data['flightradar_error'] = None
        
        return details if details else None
        
    except ImportError as e:
        logging.error(f"FR24 import error: {e}")
        with data_lock:
            plane_data['flightradar_status'] = 'unavailable'
            plane_data['flightradar_error'] = 'FlightRadar24 library not installed'
        return None
    except Exception as e:
        error_str = str(e).lower()
        if 'rate' in error_str and 'limit' in error_str:
            logging.error(f"FR24 rate limited for {callsign}")
            with data_lock:
                plane_data['flightradar_status'] = 'rate_limited'
                plane_data['flightradar_error'] = 'Too many requests - rate limited'
        else:
            logging.error(f"FR24 exception for {callsign}: {e}", exc_info=True)
            with data_lock:
                plane_data['flightradar_status'] = 'unavailable'
                plane_data['flightradar_error'] = f'Error: {str(e)[:50]}'
        return None

def fetch_plane_details(plane: Dict, radar_radius: float) -> Dict:
    """
    Fetch and cache detailed information for a single aircraft.
    
    Implements intelligent caching to reduce API calls:
    - Checks cache first before making API requests
    - Cache valid for 3× current update interval
    - Caches both successful and failed lookups
    
    Args:
        plane: Dictionary containing aircraft data
        radar_radius: Current radar radius in miles
    
    Returns:
        dict: Updated plane dictionary with 'details' key added
    """
    if plane['callsign'] == "Unknown":
        return plane
    
    callsign = plane['callsign']
    
    # Check cache first to avoid unnecessary API calls
    with data_lock:
        cache = plane_data.get('flight_details_cache', {})
        check_interval = plane_data.get('check_interval', DEFAULT_CHECK_INTERVAL)
        
        if callsign in cache:
            cached_entry = cache[callsign]
            age = (datetime.now() - cached_entry['timestamp']).total_seconds()
            # Cache is valid for 3 update intervals
            if age < (check_interval * 3):
                logging.debug(f"Using cached details for {callsign} (age: {age:.0f}s)")
                plane['details'] = cached_entry['details']
                return plane
    
    try:
        # Try OpenSky API first (lightweight, has route info)
        opensky_details = get_opensky_flight_info(plane['callsign'], plane['icao24'])
        
        # Try FlightRadar24 (more detailed but heavier)
        fr_details = get_flight_details(
            plane['callsign'],
            icao24=plane['icao24'],
            lat=plane['latitude'],
            lon=plane['longitude'],
            radar_radius=radar_radius
        )
        
        # Prioritize complete data: FR24 with origin+destination > OpenSky > partial FR24
        details = None
        if fr_details and fr_details.get('origin') and fr_details.get('destination'):
            logging.debug(f"Using complete FR24 data for {plane['callsign']}")
            details = fr_details
        elif opensky_details:
            logging.debug(f"Using OpenSky data for {plane['callsign']}")
            details = opensky_details
        elif fr_details:
            logging.debug(f"Using partial FR24 data for {plane['callsign']}")
            details = fr_details
        
        plane['details'] = details
        
        # Cache the result (even if None, to avoid repeated failed lookups)
        with data_lock:
            if 'flight_details_cache' not in plane_data:
                plane_data['flight_details_cache'] = {}
            plane_data['flight_details_cache'][callsign] = {
                'details': details,
                'timestamp': datetime.now()
            }
            
    except Exception as e:
        logging.debug(f"Failed to get details for {plane['callsign']}: {e}")
        plane['details'] = None
    
    return plane

def cleanup_flight_details_cache():
    """
    Remove stale entries from the flight details cache.
    
    Cache entries older than 10 minutes are removed to prevent unbounded growth.
    This function should be called periodically.
    """
    with data_lock:
        if 'flight_details_cache' not in plane_data:
            return
        
        cache = plane_data['flight_details_cache']
        current_time = datetime.now()
        stale_threshold = timedelta(minutes=10)
        
        # Find and remove stale entries
        to_remove = [
            callsign for callsign, entry in cache.items()
            if (current_time - entry['timestamp']) > stale_threshold
        ]
        
        for callsign in to_remove:
            del cache[callsign]
        
        if to_remove:
            logging.info(f"Cleaned up {len(to_remove)} stale cache entries")

def detect_location() -> Optional[Tuple[float, float, str]]:
    """
    Detect current location using GeoClue2 (if available) or IP geolocation.
    
    Tries GeoClue first for best accuracy, falls back to IP-based geolocation
    if GeoClue is unavailable or permission denied.
    
    Returns:
        tuple: (latitude, longitude, location_name) or None on failure
    """
    # Try GeoClue2 first using Python GObject bindings
    try:
        logging.info("Attempting GeoClue2 location detection...")
        
        # Import GeoClue2 GObject bindings
        import gi
        gi.require_version('Geoclue', '2.0')
        from gi.repository import Geoclue
        
        # Create a simple GeoClue client
        # This handles all the D-Bus complexity internally!
        clue = Geoclue.Simple.new_sync(
            'poas',  # Desktop ID
            Geoclue.AccuracyLevel.EXACT,  # Request highest accuracy
            None  # Cancellable
        )
        
        # Get the location - this may show permission dialog on first use
        location = clue.get_location()
        
        # Extract coordinates
        lat = location.get_property('latitude')
        lon = location.get_property('longitude')
        accuracy = location.get_property('accuracy')
        
        logging.info(f"GeoClue2 location: {lat}, {lon} (accuracy: {accuracy:.0f}m)")
        
        # Get location name using IP geolocation (for city name)
        location_name = f"GeoClue2 Location ({accuracy:.0f}m accuracy)"
        try:
            response = requests.get('https://ipapi.co/json/', timeout=5)
            if response.status_code == 200:
                data = response.json()
                city = data.get('city', 'Unknown')
                region = data.get('region', '')
                country = data.get('country_name', '')
                location_name = f"{city}, {region}, {country}" if region else f"{city}, {country}"
        except:
            pass  # Use default name if IP lookup fails
        
        logging.info(f"✅ GeoClue2 SUCCESS: {location_name} ({lat}, {lon})")
        return (lat, lon, location_name)
    
    except ImportError:
        logging.debug("GeoClue2 GObject bindings not available")
    except Exception as e:
        logging.debug(f"GeoClue2 detection failed: {e}")
    
    # IP-based geolocation (fallback)
    try:
        logging.info("Using IP geolocation to detect location...")
        
        # Try ipapi.co (no API key needed, good accuracy)
        response = requests.get('https://ipapi.co/json/', timeout=10)
        
        if response.status_code == 200:
            data = response.json()
            lat = data.get('latitude')
            lon = data.get('longitude')
            city = data.get('city', 'Unknown')
            region = data.get('region', '')
            country = data.get('country_name', '')
            
            if lat and lon:
                location_name = f"{city}, {region}, {country}" if region else f"{city}, {country}"
                logging.info(f"✅ IP geolocation SUCCESS: {location_name} ({lat}, {lon})")
                return (lat, lon, location_name)
    
    except Exception as e:
        logging.error(f"IP geolocation (ipapi.co) failed: {e}")
    
    # Fallback: Try ip-api.com
    try:
        logging.info("Trying fallback IP geolocation service...")
        response = requests.get('http://ip-api.com/json/', timeout=10)
        
        if response.status_code == 200:
            data = response.json()
            if data.get('status') == 'success':
                lat = data.get('lat')
                lon = data.get('lon')
                city = data.get('city', 'Unknown')
                region = data.get('regionName', '')
                country = data.get('country', '')
                
                if lat and lon:
                    location_name = f"{city}, {region}, {country}" if region else f"{city}, {country}"
                    logging.info(f"Location detected (fallback): {location_name} ({lat}, {lon})")
                    return (lat, lon, location_name)
    
    except Exception as e:
        logging.error(f"Fallback IP geolocation failed: {e}")
    
    logging.error("All location detection methods failed")
    return (None, None, None)

# ===== GUI CLASSES =====

class RadarWidget(Gtk.DrawingArea):
    """
    Custom GTK widget for displaying aircraft on a radar-style circular display.
    
    Features:
    - Rotating radar sweep with trail effect
    - Aircraft displayed as colored dots based on altitude
    - Historical position trails
    - Velocity vectors showing heading and speed
    - Configurable radar and alert radius circles
    - Real-time statistics display
    - Airport icon for airport locations
    """
    
    # OPT #3: Pre-calculated trigonometry constants (class-level)
    ANGLE_NORTH = math.radians(-90)
    ANGLE_SOUTH = math.radians(90) 
    ANGLE_EAST = math.radians(0)
    ANGLE_WEST = math.radians(180)
    TWO_PI = 2 * math.pi
    
    # Pre-calculate sweep trail angles and alphas
    TRAIL_OFFSETS = list(range(5, 35, 5))
    TRAIL_ANGLES = [math.radians(-offset - 90) for offset in TRAIL_OFFSETS]
    TRAIL_ALPHAS = [0.3 * (1 - offset / 35) for offset in TRAIL_OFFSETS]
    
    def __init__(self):
        """Initialize the radar widget with default settings."""
        super().__init__()
        self.set_draw_func(self.on_draw)
        
        # Radar configuration
        self.sweep_angle = 0  # Current sweep angle in degrees
        self.radar_radius = RADAR_RADIUS_MILES  # Display radius in miles
        self.alert_radius = ALERT_RADIUS_MILES  # Alert zone radius in miles
        
        # Display options
        self.show_trails = True  # Show historical position trails
        self.show_unknown = True  # Show aircraft with unknown altitude
        self.show_vectors = True  # Show velocity/heading vectors
        self.show_cities = True  # Show towns and cities
        self.paused = False  # Pause flag for animation
        
    def on_draw(self, area, cr, width, height):
        """
        Draw the radar display using Cairo graphics.
        
        Args:
            area: The drawing area widget
            cr: Cairo context for drawing
            width: Widget width in pixels
            height: Widget height in pixels
        """
        # OPT #2: Set font face once for entire frame
        cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        
        # OPT #6: Cache frequently-accessed attributes
        radar_radius = self.radar_radius
        alert_radius = self.alert_radius
        show_trails = self.show_trails
        show_vectors = self.show_vectors
        show_cities = self.show_cities
        show_unknown = self.show_unknown
        
        # Draw dark background
        cr.set_source_rgb(0.1, 0.1, 0.12)
        cr.paint()
        
        # Calculate radar display parameters
        center_x = width / 2
        center_y = height / 2
        radius = min(width, height) / 2 - RADAR_MARGIN_PX  # Leave margin for labels
        
        # Draw range circles (33%, 67%, 100% of radius)
        # OPT #3: Use pre-calculated TWO_PI constant
        cr.set_source_rgba(0.2, 0.8, 0.2, 0.3)
        cr.set_line_width(1)
        for r_mult in [0.33, 0.67, 1.0]:
            cr.arc(center_x, center_y, radius * r_mult, 0, self.TWO_PI)
            cr.stroke()
        
        # Draw alert radius circle (dotted yellow line)
        if alert_radius < radar_radius:
            alert_scaled = (alert_radius / radar_radius) * radius
            cr.set_source_rgba(1.0, 0.8, 0.0, 0.6)
            cr.set_line_width(2)
            cr.set_dash([5, 5])  # Dotted line
            cr.arc(center_x, center_y, alert_scaled, 0, self.TWO_PI)
            cr.stroke()
            cr.set_dash([])  # Reset to solid line
        
        # Draw crosshairs
        cr.move_to(center_x, center_y - radius)
        cr.line_to(center_x, center_y + radius)
        cr.move_to(center_x - radius, center_y)
        cr.line_to(center_x + radius, center_y)
        cr.stroke()
        
        # Draw cardinal direction labels
        cr.set_source_rgb(0.2, 0.8, 0.2)
        # Font face already set at top of on_draw
        cr.set_font_size(16)
        
        cr.move_to(center_x - 5, center_y - radius - 10)
        cr.show_text("N")
        cr.move_to(center_x - 5, center_y + radius + 20)
        cr.show_text("S")
        cr.move_to(center_x - radius - 20, center_y + 5)
        cr.show_text("W")
        cr.move_to(center_x + radius + 10, center_y + 5)
        cr.show_text("E")
        
        # Draw rotating radar sweep line
        sweep_rad = math.radians(self.sweep_angle - 90)  # -90 to start at north
        cr.set_source_rgba(0.3, 0.9, 0.9, 0.6)
        cr.set_line_width(2)
        cr.move_to(center_x, center_y)
        cr.line_to(
            center_x + radius * math.cos(sweep_rad),
            center_y + radius * math.sin(sweep_rad)
        )
        cr.stroke()
        
        # Draw sweep trail with fading effect
        # OPT #3: Use pre-calculated trail angles and alphas
        for trail_rad, alpha in zip(self.TRAIL_ANGLES, self.TRAIL_ALPHAS):
            # Adjust angle based on current sweep
            adjusted_angle = trail_rad + math.radians(self.sweep_angle)
            cr.set_source_rgba(0.3, 0.9, 0.9, alpha)
            cr.set_line_width(1)
            cr.move_to(center_x, center_y)
            cr.line_to(
                center_x + radius * math.cos(adjusted_angle),
                center_y + radius * math.sin(adjusted_angle)
            )
            cr.stroke()
        
        # Draw center marker (location indicator)
        # Airport locations get a runway cross icon, others get a circle
        location_name = plane_data.get('current_location_name', 'Default Location')
        is_airport = 'Airport' in location_name
        
        if is_airport:
            # Draw runway cross for airports
            cr.set_source_rgb(1.0, 0.8, 0.0)
            cr.set_line_width(3)
            # Horizontal runway
            cr.move_to(center_x - 8, center_y)
            cr.line_to(center_x + 8, center_y)
            # Vertical runway
            cr.move_to(center_x, center_y - 8)
            cr.line_to(center_x, center_y + 8)
            cr.stroke()
            # Small center circle
            cr.arc(center_x, center_y, 2, 0, self.TWO_PI)
            cr.fill()
        else:
            # Draw regular circle marker
            cr.set_source_rgb(1.0, 0.8, 0.0)
            cr.arc(center_x, center_y, RADAR_CENTER_MARKER_SIZE, 0, self.TWO_PI)
            cr.fill()
        
        # Draw cities and towns if enabled
        if show_cities:
            cities = get_uk_cities()
            for city_name, city_data in cities.items():
                # Skip metadata entries (keys starting with _)
                if city_name.startswith('_'):
                    continue
                
                # Unpack city data
                city_lat, city_lon, population, is_capital = city_data
                
                # Calculate distance from center
                dist = get_distance_miles(MY_LATITUDE, MY_LONGITUDE, city_lat, city_lon)
                
                # Only show cities within radar range
                if dist > radar_radius:
                    continue
                
                # Skip if city is too close to center (< 1 mile)
                if dist < 1:
                    continue
                
                # Scale visibility based on radar radius and population
                # Smaller radar = show fewer cities (only major ones)
                min_population = 0
                if radar_radius <= 20:
                    min_population = 200000  # Only major cities
                elif radar_radius <= 50:
                    min_population = 100000  # Medium+ cities
                # else show all
                
                if population < min_population and not is_capital:
                    continue
                
                # Convert to screen coordinates
                angle = math.atan2(city_lon - MY_LONGITUDE, city_lat - MY_LATITUDE)
                scaled_dist = (dist / radar_radius) * radius
                
                x = center_x + scaled_dist * math.sin(angle)
                y = center_y - scaled_dist * math.cos(angle)
                
                # Draw city marker
                if is_capital:
                    # Capital cities - larger, star-like marker
                    cr.set_source_rgba(0.9, 0.9, 0.9, 0.8)
                    cr.arc(x, y, 4, 0, self.TWO_PI)
                    cr.fill()
                    # Outer ring
                    cr.arc(x, y, RADAR_AIRCRAFT_SIZE_NEARBY, 0, self.TWO_PI)
                    cr.set_line_width(1)
                    cr.stroke()
                else:
                    # Regular cities - smaller dot
                    cr.set_source_rgba(0.7, 0.7, 0.7, 0.6)
                    size = 3 if population > 300000 else 2
                    cr.arc(x, y, size, 0, self.TWO_PI)
                    cr.fill()
                
                # Draw city label (scaled by population)
                cr.set_source_rgba(0.7, 0.7, 0.7, 0.8)
                
                # Font size based on population and capital status
                if is_capital:
                    font_size = 11
                elif population > 500000:
                    font_size = 10
                elif population > 200000:
                    font_size = 9
                else:
                    font_size = 8
                
                cr.set_font_size(font_size)
                
                # Position label to avoid overlapping marker
                label_offset_x = 8
                label_offset_y = 4
                
                cr.move_to(x + label_offset_x, y + label_offset_y)
                cr.show_text(city_name)
        
        # Get current aircraft data (thread-safe copy)
        with data_lock:
            all_planes = plane_data['all_planes'].copy()
            nearby = plane_data['nearby_planes'].copy()
            history = plane_data['plane_history'].copy()
        
        # Draw aircraft position trails
        if show_trails:
            # Create lookup dictionary for current plane data
            plane_lookup = {p['callsign']: p for p in all_planes if p.get('callsign')}
            
            for callsign, trail in history.items():
                plane = plane_lookup.get(callsign)
                if not plane:
                    continue
                    
                # Skip planes with unknown altitude if filter is enabled
                if not show_unknown and plane.get('altitude') is None:
                    continue
                
                # Get color based on altitude
                color = self.get_altitude_color(plane.get('altitude'))
                
                # Draw last 3 positions as trail
                for i, (lat, lon, timestamp) in enumerate(trail[-RADAR_TRAIL_POSITIONS_SHOW:]):
                    if lat is None or lon is None:
                        continue
                    
                    # OPT #1: Use cached distance from plane if available
                    # Only calculate if plane not found or distance not cached
                    dist = plane.get('distance')
                    if dist is None:
                        dist = get_distance_miles(MY_LATITUDE, MY_LONGITUDE, lat, lon)
                    
                    if dist > radar_radius:
                        continue
                    
                    # Convert lat/lon to screen coordinates
                    angle = math.atan2(lon - MY_LONGITUDE, lat - MY_LATITUDE)
                    scaled_dist = (dist / radar_radius) * radius
                    
                    x = center_x + scaled_dist * math.sin(angle)
                    y = center_y - scaled_dist * math.cos(angle)
                    
                    # Draw trail dot with fading alpha
                    alpha = 0.3 if i == 0 else 0.5
                    cr.set_source_rgba(color[0], color[1], color[2], alpha)
                    cr.arc(x, y, RADAR_AIRCRAFT_SIZE_TRAIL, 0, self.TWO_PI)
                    cr.fill()
        
        # Create lookup for nearby planes (to highlight them differently)
        # Respect show_unknown filter - exclude unknown-altitude planes if filter is active
        nearby_callsigns = {
            p['callsign']: i for i, p in enumerate(nearby)
            if show_unknown or p.get('altitude') is not None
        }
        
        # Draw all aircraft
        for plane in all_planes:
            lat = plane.get('latitude')
            lon = plane.get('longitude')
            callsign = plane.get('callsign', 'Unknown')
            altitude = plane.get('altitude')
            heading = plane.get('heading')
            velocity = plane.get('velocity')
            
            # Skip planes with unknown altitude if filter is enabled
            if not show_unknown and altitude is None:
                continue
            
            # Skip planes without position
            if lat is None or lon is None:
                continue
            
            # OPT #1: Use cached distance instead of recalculating
            dist = plane.get('distance')
            if dist is None:
                # Fallback if distance wasn't cached
                dist = get_distance_miles(MY_LATITUDE, MY_LONGITUDE, lat, lon)
            
            if dist > radar_radius:
                continue
            
            # Convert lat/lon to screen coordinates
            angle = math.atan2(lon - MY_LONGITUDE, lat - MY_LATITUDE)
            scaled_dist = (dist / radar_radius) * radius
            
            x = center_x + scaled_dist * math.sin(angle)
            y = center_y - scaled_dist * math.cos(angle)
            
            # Get color based on altitude
            color = self.get_altitude_color(altitude)
            
            # Draw velocity vector (heading arrow) if enabled
            if show_vectors and heading is not None and velocity is not None:
                heading_rad = math.radians(heading - 90)  # -90 for north=0
                
                # Fixed vector length based on velocity (20-40px)
                # Scaled so 200 knots = 20px, 500+ knots = 40px
                vector_length = min(20 + (velocity / 500 * 20), 40) if velocity > 0 else 0
                
                if vector_length > 0:
                    end_x = x + vector_length * math.cos(heading_rad)
                    end_y = y + vector_length * math.sin(heading_rad)
                    
                    # Draw vector line
                    cr.set_source_rgba(color[0], color[1], color[2], 0.8)
                    cr.set_line_width(2.5)
                    cr.move_to(x, y)
                    cr.line_to(end_x, end_y)
                    cr.stroke()
                    
                    # Draw arrowhead
                    arrow_size = RADAR_ARROW_SIZE_PX
                    arrow_angle = RADAR_ARROW_ANGLE_DEG  # degrees
                    left_angle = heading_rad - math.radians(180 - arrow_angle)
                    right_angle = heading_rad - math.radians(180 + arrow_angle)
                    
                    cr.set_line_width(2.5)
                    cr.move_to(end_x, end_y)
                    cr.line_to(
                        end_x + arrow_size * math.cos(left_angle),
                        end_y + arrow_size * math.sin(left_angle)
                    )
                    cr.move_to(end_x, end_y)
                    cr.line_to(
                        end_x + arrow_size * math.cos(right_angle),
                        end_y + arrow_size * math.sin(right_angle)
                    )
                    cr.stroke()
            
            # Draw aircraft marker
            if callsign in nearby_callsigns:
                # Nearby plane - red circle with number
                cr.set_source_rgb(1.0, 0.2, 0.2)
                cr.arc(x, y, RADAR_AIRCRAFT_SIZE_NEARBY, 0, self.TWO_PI)
                cr.fill()
                
                # Draw index number
                cr.set_source_rgb(1.0, 1.0, 1.0)
                cr.set_font_size(14)
                cr.move_to(x - 5, y + 5)
                cr.show_text(str(nearby_callsigns[callsign] + 1))
            else:
                # Distant plane - colored dot
                cr.set_source_rgb(color[0], color[1], color[2])
                cr.arc(x, y, RADAR_AIRCRAFT_SIZE_DISTANT, 0, self.TWO_PI)
                cr.fill()
                
                # Draw callsign label
                if callsign != "Unknown":
                    cr.set_font_size(13)
                    cr.set_source_rgba(0.2, 0.8, 0.2, 0.9)
                    # Position label to avoid overlapping with vector
                    cr.move_to(x + RADAR_LABEL_OFFSET_X, y + RADAR_LABEL_OFFSET_Y)
                    cr.show_text(callsign[:8])  # Truncate long callsigns
        
        # Draw statistics in top-left corner
        cr.set_source_rgb(0.2, 0.8, 0.2)
        cr.set_font_size(12)
        
        # Count tracked aircraft
        tracking_count = sum(
            1 for p in all_planes
            if p.get('latitude') and p.get('longitude')
            and (show_unknown or p.get('altitude') is not None)
            and get_distance_miles(MY_LATITUDE, MY_LONGITUDE,
                                  p['latitude'], p['longitude']) <= radar_radius
        )
        
        # Get update status information
        check_interval = plane_data.get('check_interval', 30)
        status_msg = plane_data.get('status_message', '')
        
        # Parse countdown from status message
        countdown = 0
        if 'Next update in' in status_msg:
            try:
                countdown = int(status_msg.split('in ')[1].split('s')[0])
            except:
                countdown = 0
        elif 'Updating' in status_msg:
            countdown = 0
        
        # Build statistics list (top-left)
        stats = [
            f"Range: {radar_radius} mi",
            f"Alert: {alert_radius} mi",
            f"Tracking: {tracking_count}",
            f"Overhead: {len(nearby)}",
            f"Update: {countdown}/{check_interval}s",
        ]
        
        # Draw statistics (top-left)
        y_pos = 20
        for stat in stats:
            cr.move_to(10, y_pos)
            cr.show_text(stat)
            y_pos += 20
        
        # Draw API credits in top-right corner with color coding
        if plane_data.get('api_credits'):
            credits = plane_data['api_credits']
            check_interval = plane_data.get('check_interval', DEFAULT_CHECK_INTERVAL)
            credits_text = f"Credits: {credits}"
            
            # Measure text width for right alignment
            cr.set_font_size(12)
            extents = cr.text_extents(credits_text)
            text_width = extents.width
            
            # Color code based on update interval (consumption rate)
            if check_interval >= 60:
                # Slow (60s) - Green (low consumption)
                cr.set_source_rgb(0.29, 0.87, 0.50)  # #4ade80
            elif check_interval >= 30:
                # Normal (30s) - Yellow/Amber (moderate consumption)
                cr.set_source_rgb(0.98, 0.75, 0.14)  # #fbbf24
            else:
                # Fast (15s) - Red (high consumption)
                cr.set_source_rgb(0.94, 0.27, 0.27)  # #ef4444
            
            # Draw right-aligned at top-right
            cr.move_to(width - text_width - 10, 20)
            cr.show_text(credits_text)
        
        # Draw location name at bottom left
        cr.set_source_rgb(0.2, 0.8, 0.2)
        cr.set_font_size(12)
        cr.move_to(10, height - 10)
        cr.show_text(f"Location: {location_name}")
        
        # Draw altitude color legend at bottom right
        cr.set_font_size(11)
        legend_x = width - 160
        legend_y = height - 80
        
        # Legend title
        cr.set_source_rgb(0.2, 0.8, 0.2)
        cr.move_to(legend_x, legend_y)
        cr.show_text("Altitude Colors:")
        legend_y += 18
        
        # High altitude (red)
        cr.set_source_rgb(1.0, 0.2, 0.2)
        cr.arc(legend_x + 8, legend_y - 4, 4, 0, self.TWO_PI)
        cr.fill()
        cr.set_source_rgb(0.9, 0.9, 0.9)
        cr.move_to(legend_x + 20, legend_y)
        cr.show_text(">25,000 ft")
        legend_y += 16
        
        # Medium altitude (yellow)
        cr.set_source_rgb(1.0, 1.0, 0.0)
        cr.arc(legend_x + 8, legend_y - 4, 4, 0, self.TWO_PI)
        cr.fill()
        cr.set_source_rgb(0.9, 0.9, 0.9)
        cr.move_to(legend_x + 20, legend_y)
        cr.show_text("10,000-25,000 ft")
        legend_y += 16
        
        # Low altitude (white)
        cr.set_source_rgb(1.0, 1.0, 1.0)
        cr.arc(legend_x + 8, legend_y - 4, 4, 0, self.TWO_PI)
        cr.fill()
        cr.set_source_rgb(0.9, 0.9, 0.9)
        cr.move_to(legend_x + 20, legend_y)
        cr.show_text("<10,000 ft")
        legend_y += 16
        
        # Unknown altitude (green)
        cr.set_source_rgb(0.2, 0.8, 0.2)
        cr.arc(legend_x + 8, legend_y - 4, 4, 0, self.TWO_PI)
        cr.fill()
        cr.set_source_rgb(0.9, 0.9, 0.9)
        cr.move_to(legend_x + 20, legend_y)
        cr.show_text("Unknown")
    
    def get_altitude_color(self, altitude_meters):
        """
        Get RGB color tuple based on aircraft altitude.
        
        Color scheme:
        - Green: Unknown altitude
        - White: Low altitude (<10,000 ft)
        - Yellow: Medium altitude (10,000-25,000 ft)
        - Red: High altitude (>25,000 ft)
        
        Args:
            altitude_meters: Altitude in meters (can be None)
        
        Returns:
            tuple: (R, G, B) color values in range 0-1
        """
        if altitude_meters is None:
            return (0.2, 0.8, 0.2)  # Green for unknown
        
        feet = meters_to_feet(altitude_meters)
        if feet is None:
            return (0.2, 0.8, 0.2)  # Green for unknown
        
        if feet < 10000:
            return (1.0, 1.0, 1.0)  # White - low altitude
        elif feet < 25000:
            return (1.0, 1.0, 0.0)  # Yellow - medium altitude
        else:
            return (1.0, 0.2, 0.2)  # Red - high altitude
    
    def update_sweep(self, elapsed_time, check_interval):
        """
        Update radar sweep angle based on elapsed time.
        
        Args:
            elapsed_time: Seconds since sweep started
            check_interval: Current update interval in seconds
        """
        # Calculate sweep angle (360 degrees per update interval)
        self.sweep_angle = (elapsed_time / check_interval * 360) % 360
        
        # Request redraw if not paused
        if not self.paused:
            self.queue_draw()

class PlaneTrackerWindow(Adw.ApplicationWindow):
    """
    Main application window containing all UI elements.
    
    Structure:
    - Header bar with app title
    - Left panel: Aircraft list, location settings, display controls
    - Right panel: Radar display
    
    Features:
    - Real-time aircraft tracking and display
    - Configurable location and radar parameters
    - Interactive aircraft list with FlightRadar24 integration
    - Pause animation during user interaction
    - Sound alerts for new aircraft
    """
    
    def __init__(self, **kwargs):
        """Initialize the main window and all UI components."""
        super().__init__(**kwargs)
        
        self.set_title("Plane Overhead Alert System (POAS)")
        self.set_default_size(1200, 700)
        
        # Set window icon to match desktop file
        self.set_icon_name("airplane-mode-symbolic")
        
        # Create header bar
        header = Adw.HeaderBar()
        
        # Create main container
        main_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.set_content(main_box)
        main_box.append(header)
        
        # Create content area with left panel and radar
        content_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        content_box.set_margin_start(10)
        content_box.set_margin_end(10)
        content_box.set_margin_top(10)
        content_box.set_margin_bottom(10)
        main_box.append(content_box)
        
        # Create left panel (aircraft list and controls)
        left_panel = self.create_left_panel()
        content_box.append(left_panel)
        
        # Create radar display
        self.radar = RadarWidget()
        self.radar.set_hexpand(True)  # Fill available horizontal space
        self.radar.set_vexpand(True)  # Fill available vertical space
        content_box.append(self.radar)
        
        # Initialize timing for data updates and animation
        self.last_data_update = datetime.now()
        self.sweep_start_time = datetime.now()
        self.paused_for_interaction = False  # Flag to pause updates during UI interaction
        
        # Store timer IDs for cleanup
        self.animation_timer_id = None
        self.credits_timer_id = None
        self.initial_credits_timer_id = None
        
        # Set initial status message
        with data_lock:
            plane_data['status_message'] = 'Starting up...'
        
        # Start background data fetching thread
        self.start_data_fetcher()
        
        # Start animation timer (60 FPS)
        self.animation_timer_id = GLib.timeout_add(16, self.update_animation)
        
        # Start credits display update timer (every 30 seconds)
        self.credits_timer_id = GLib.timeout_add(30000, self.periodic_credits_update)
        
        # Initial credits display update (after a short delay to let data load)
        self.initial_credits_timer_id = GLib.timeout_add(2000, self.update_credits_display)
        
        # Connect cleanup handler
        self.connect('close-request', self.on_close_request)
        
    def on_close_request(self, window):
        """
        Clean up resources before window closes.
        
        This prevents GTK warnings about broken active state accounting
        by properly removing timers and clearing the paused state.
        """
        # Remove all timers
        if self.animation_timer_id is not None:
            GLib.source_remove(self.animation_timer_id)
            self.animation_timer_id = None
        
        if self.credits_timer_id is not None:
            GLib.source_remove(self.credits_timer_id)
            self.credits_timer_id = None
        
        if self.initial_credits_timer_id is not None:
            GLib.source_remove(self.initial_credits_timer_id)
            self.initial_credits_timer_id = None
        
        # Clear paused state
        self.paused_for_interaction = False
        
        # Allow window to close
        return False
    
    def create_left_panel(self):
        """
        Create the left panel containing aircraft list and controls.
        
        Returns:
            Gtk.ScrolledWindow: Scrollable container with all left panel elements
        """
        # Create main scrollable container for entire left panel
        main_scroll = Gtk.ScrolledWindow()
        main_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        main_scroll.set_size_request(400, -1)
        
        # Create panel inside scroll
        panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        main_scroll.set_child(panel)
        
        # Aircraft list header
        list_label = Gtk.Label(label="✈ Overhead Aircraft")
        list_label.add_css_class("title-2")
        panel.append(list_label)
        
        # Scrollable aircraft list (this takes vertical space, doesn't expand panel)
        scroll = Gtk.ScrolledWindow()
        scroll.set_vexpand(True)
        scroll.set_min_content_height(200)  # Minimum height for plane list
        self.plane_list = Gtk.ListBox()
        self.plane_list.add_css_class("boxed-list")
        scroll.set_child(self.plane_list)
        
        # Connect click handler for opening FlightRadar24
        # Connected once here to avoid multiple handlers
        self.plane_list.connect("row-activated", self.on_plane_row_clicked)
        
        # Add motion controller to pause animation when hovering over list
        list_motion_controller = Gtk.EventControllerMotion()
        list_motion_controller.connect("enter", self.on_plane_list_enter)
        list_motion_controller.connect("leave", self.on_plane_list_leave)
        scroll.add_controller(list_motion_controller)
        
        panel.append(scroll)
        
        # === CONTROLS SECTION ===
        # Collapsible section for radar and display controls
        self.controls_expander = Adw.ExpanderRow()
        self.controls_expander.set_title("Controls")
        self.controls_expander.set_expanded(False)  # Start collapsed
        
        # Pause animation and updates when expanded
        self.controls_expander.connect("notify::expanded", self.on_controls_expanded)
        
        controls_list = Gtk.ListBox()
        controls_list.add_css_class("boxed-list")
        controls_list.set_selection_mode(Gtk.SelectionMode.NONE)
        
        # Radar radius selector
        radius_row = Adw.ActionRow()
        radius_row.set_title("Radar Radius")
        
        self.radius_dropdown = Gtk.DropDown()
        radius_values = [5, 10, 15, 20, 25, 30, 35, 40, 45, 50, 75, 100, 150, 200, 250, 300]
        radius_strings = Gtk.StringList()
        for value in radius_values:
            radius_strings.append(f"{value} mi")
        
        self.radius_dropdown.set_model(radius_strings)
        self.radius_dropdown.set_selected(radius_values.index(RADAR_RADIUS_MILES))
        self.radius_dropdown.connect("notify::selected", 
                                     self.on_radius_dropdown_changed, radius_values)
        
        radius_row.add_suffix(self.radius_dropdown)
        controls_list.append(radius_row)
        
        # Alert radius selector
        alert_row = Adw.ActionRow()
        alert_row.set_title("Alert Radius")
        alert_row.set_subtitle("Planes within this radius trigger alerts")
        
        self.alert_dropdown = Gtk.DropDown()
        alert_values = [1, 2, 3, 4, 5, 10]
        alert_strings = Gtk.StringList()
        for value in alert_values:
            alert_strings.append(f"{value} mi")
        
        self.alert_dropdown.set_model(alert_strings)
        self.alert_dropdown.set_selected(alert_values.index(ALERT_RADIUS_MILES))
        self.alert_dropdown.connect("notify::selected", 
                                    self.on_alert_dropdown_changed, alert_values)
        
        alert_row.add_suffix(self.alert_dropdown)
        controls_list.append(alert_row)
        
        # Update speed selector (Fast/Normal/Slow)
        interval_row = Adw.ActionRow()
        interval_row.set_title("Update Speed")
        interval_row.set_subtitle("How often to fetch new plane data")
        interval_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=5)
        
        # Create radio button group
        self.interval_buttons = {}
        intervals = [("Fast", 15), ("Normal", 30), ("Slow", 60)]
        first_button = None
        
        for label, seconds in intervals:
            if first_button is None:
                button = Gtk.CheckButton(label=label)
                first_button = button
            else:
                button = Gtk.CheckButton(label=label, group=first_button)
            
            button.connect("toggled", self.on_interval_changed, seconds)
            self.interval_buttons[seconds] = button
            interval_box.append(button)
            
            if seconds == DEFAULT_CHECK_INTERVAL:
                button.set_active(True)
        
        interval_row.add_suffix(interval_box)
        controls_list.append(interval_row)
        
        # Show plane trails toggle
        trails_row = Adw.ActionRow()
        trails_row.set_title("Show Plane Trails")
        trails_switch = Gtk.Switch()
        trails_switch.set_active(True)
        trails_switch.set_valign(Gtk.Align.CENTER)
        trails_switch.connect("notify::active", self.on_trails_toggled)
        trails_row.add_suffix(trails_switch)
        trails_row.set_activatable_widget(trails_switch)
        controls_list.append(trails_row)
        
        # Show velocity vectors toggle
        vectors_row = Adw.ActionRow()
        vectors_row.set_title("Show Velocity Vectors")
        vectors_switch = Gtk.Switch()
        vectors_switch.set_active(True)
        vectors_switch.set_valign(Gtk.Align.CENTER)
        vectors_switch.connect("notify::active", self.on_vectors_toggled)
        vectors_row.add_suffix(vectors_switch)
        vectors_row.set_activatable_widget(vectors_switch)
        controls_list.append(vectors_row)
        
        # Show unknown altitude toggle
        unknown_row = Adw.ActionRow()
        unknown_row.set_title("Show Unknown Altitude")
        unknown_switch = Gtk.Switch()
        unknown_switch.set_active(True)
        unknown_switch.set_valign(Gtk.Align.CENTER)
        unknown_switch.connect("notify::active", self.on_unknown_toggled)
        unknown_row.add_suffix(unknown_switch)
        unknown_row.set_activatable_widget(unknown_switch)
        controls_list.append(unknown_row)
        
        # Show cities toggle
        cities_row = Adw.ActionRow()
        cities_row.set_title("Show Towns and Cities")
        cities_switch = Gtk.Switch()
        cities_switch.set_active(True)
        cities_switch.set_valign(Gtk.Align.CENTER)
        cities_switch.connect("notify::active", self.on_cities_toggled)
        cities_row.add_suffix(cities_switch)
        cities_row.set_activatable_widget(cities_switch)
        controls_list.append(cities_row)
        
        # Sound alerts toggle
        sound_row = Adw.ActionRow()
        sound_row.set_title("Sound Alerts")
        self.sound_switch = Gtk.Switch()
        self.sound_switch.set_active(SOUND_ALERTS)
        self.sound_switch.set_valign(Gtk.Align.CENTER)
        sound_row.add_suffix(self.sound_switch)
        sound_row.set_activatable_widget(self.sound_switch)
        controls_list.append(sound_row)
        
        # Desktop notifications toggle
        notifications_row = Adw.ActionRow()
        notifications_row.set_title("Desktop Notifications")
        self.notifications_switch = Gtk.Switch()
        self.notifications_switch.set_active(True)  # Enabled by default
        self.notifications_switch.set_valign(Gtk.Align.CENTER)
        notifications_row.add_suffix(self.notifications_switch)
        notifications_row.set_activatable_widget(self.notifications_switch)
        controls_list.append(notifications_row)
        
        # Add controls to expander and panel
        self.controls_expander.add_row(controls_list)
        controls_group = Adw.PreferencesGroup()
        controls_group.add(self.controls_expander)
        panel.append(controls_group)
        
        # === LOCATION & API SETTINGS SECTION ===
        # Collapsible section for location and API configuration
        location_group = Adw.PreferencesGroup()
        
        self.location_expander = Adw.ExpanderRow()
        self.location_expander.set_title("Location and API")
        self.location_expander.set_expanded(False)  # Start collapsed
        
        # Pause animation and updates when expanded
        self.location_expander.connect("notify::expanded", self.on_location_expanded)
        
        location_list = Gtk.ListBox()
        location_list.add_css_class("boxed-list")
        location_list.set_selection_mode(Gtk.SelectionMode.NONE)
        
        # === API STATUS SECTION ===
        # OpenSky Network status
        self.opensky_status_row = Adw.ActionRow()
        self.opensky_status_row.set_title("OpenSky Network")
        self.opensky_status_row.set_subtitle("⏳ Initializing...")
        location_list.append(self.opensky_status_row)
        
        # FlightRadar24 status
        self.flightradar_status_row = Adw.ActionRow()
        self.flightradar_status_row.set_title("FlightRadar24")
        self.flightradar_status_row.set_subtitle("Route details")
        location_list.append(self.flightradar_status_row)
        
        # Preset locations dropdown
        preset_row = Adw.ActionRow()
        preset_row.set_title("Preset Locations")
        preset_row.set_subtitle("Quick select common locations")
        
        self.location_dropdown = Gtk.DropDown()
        location_strings = Gtk.StringList()
        self.location_keys = list(PRESET_LOCATIONS.keys())
        for name in self.location_keys:
            location_strings.append(name)
        
        self.location_dropdown.set_model(location_strings)
        self.location_dropdown.set_selected(0)  # Default to first location
        self.location_dropdown.connect("notify::selected", self.on_location_preset_changed)
        
        preset_row.add_suffix(self.location_dropdown)
        location_list.append(preset_row)
        
        # Manual latitude entry
        lat_row = Adw.ActionRow()
        lat_row.set_title("Latitude")
        self.lat_entry = Gtk.Entry()
        self.lat_entry.set_text(str(MY_LATITUDE))
        self.lat_entry.set_width_chars(12)
        lat_row.add_suffix(self.lat_entry)
        location_list.append(lat_row)
        
        # Manual longitude entry
        lon_row = Adw.ActionRow()
        lon_row.set_title("Longitude")
        self.lon_entry = Gtk.Entry()
        self.lon_entry.set_text(str(MY_LONGITUDE))
        self.lon_entry.set_width_chars(12)
        lon_row.add_suffix(self.lon_entry)
        location_list.append(lon_row)
        
        # Detect Location button
        detect_row = Adw.ActionRow()
        detect_row.set_title("Auto-detect Location")
        detect_row.set_subtitle("Use IP geolocation to find your location")
        detect_button = Gtk.Button(label="Detect My Location")
        detect_button.add_css_class("suggested-action")
        detect_button.connect("clicked", self.on_detect_location)
        detect_row.add_suffix(detect_button)
        location_list.append(detect_row)
        
        # Set as Default button
        default_row = Adw.ActionRow()
        default_row.set_title("Save as Default Location")
        default_row.set_subtitle("Use current coordinates on startup")
        default_button = Gtk.Button(label="Set as Default")
        default_button.connect("clicked", self.on_set_default_location)
        default_row.add_suffix(default_button)
        location_list.append(default_row)
        
        # OpenSky Client ID entry
        client_id_row = Adw.ActionRow()
        client_id_row.set_title("OpenSky Client ID")
        self.client_id_entry = Gtk.Entry()
        self.client_id_entry.set_text(OPENSKY_CLIENT_ID if OPENSKY_CLIENT_ID else "")
        self.client_id_entry.set_width_chars(25)
        client_id_row.add_suffix(self.client_id_entry)
        location_list.append(client_id_row)
        
        # OpenSky Client Secret entry (password field)
        client_secret_row = Adw.ActionRow()
        client_secret_row.set_title("OpenSky Client Secret")
        self.client_secret_entry = Gtk.Entry()
        self.client_secret_entry.set_text(OPENSKY_CLIENT_SECRET if OPENSKY_CLIENT_SECRET else "")
        self.client_secret_entry.set_width_chars(25)
        self.client_secret_entry.set_visibility(False)  # Hide password
        client_secret_row.add_suffix(self.client_secret_entry)
        location_list.append(client_secret_row)
        
        # API Credits status display
        credits_row = Adw.ActionRow()
        credits_row.set_title("API Credits Status")
        self.credits_status_label = Gtk.Label()
        self.credits_status_label.set_text("Loading...")
        credits_row.add_suffix(self.credits_status_label)
        location_list.append(credits_row)
        
        # Refresh credits button
        refresh_row = Adw.ActionRow()
        refresh_row.set_title("Refresh Credits Info")
        refresh_row.set_subtitle("Force an immediate API call to update credits")
        refresh_button = Gtk.Button(label="Refresh Now")
        refresh_button.connect("clicked", self.on_refresh_credits)
        refresh_row.add_suffix(refresh_button)
        location_list.append(refresh_row)
        
        # Apply settings button
        apply_row = Adw.ActionRow()
        apply_row.set_title("Apply Changes")
        apply_button = Gtk.Button(label="Apply")
        apply_button.add_css_class("suggested-action")  # Highlight button
        apply_button.connect("clicked", self.on_apply_location_settings)
        apply_row.add_suffix(apply_button)
        location_list.append(apply_row)
        
        # Add location settings to expander and panel
        self.location_expander.add_row(location_list)
        location_group.add(self.location_expander)
        panel.append(location_group)
        
        return main_scroll
    
    # === EVENT HANDLERS ===
    
    def on_radius_dropdown_changed(self, dropdown, param, values):
        """Handle radar radius selection change."""
        selected = dropdown.get_selected()
        value = values[selected]
        self.radar.radar_radius = value
        logging.info(f"Radar radius changed to {value} mi")
        if not self.radar.paused:
            self.radar.queue_draw()
    
    def on_alert_dropdown_changed(self, dropdown, param, values):
        """Handle alert radius selection change."""
        selected = dropdown.get_selected()
        value = values[selected]
        self.radar.alert_radius = value
        logging.info(f"Alert radius changed to {value} mi")
        if not self.radar.paused:
            self.radar.queue_draw()
    
    def on_trails_toggled(self, switch, param):
        """Handle show trails toggle."""
        self.radar.show_trails = switch.get_active()
        if not self.radar.paused:
            self.radar.queue_draw()
    
    def on_vectors_toggled(self, switch, param):
        """Handle show velocity vectors toggle."""
        self.radar.show_vectors = switch.get_active()
        if not self.radar.paused:
            self.radar.queue_draw()
    
    def on_unknown_toggled(self, switch, param):
        """Handle show unknown altitude toggle."""
        self.radar.show_unknown = switch.get_active()
        if not self.radar.paused:
            self.radar.queue_draw()
    
    def on_cities_toggled(self, switch, param):
        """Handle show towns & cities toggle."""
        self.radar.show_cities = switch.get_active()
        if not self.radar.paused:
            self.radar.queue_draw()
    
    def on_controls_expanded(self, expander, param):
        """Pause/resume animation and updates when controls section is toggled."""
        # Check if ANY expander is open
        any_expanded = (self.controls_expander.get_expanded() or 
                       self.location_expander.get_expanded())
        
        if any_expanded:
            self.radar.paused = True
            self.paused_for_interaction = True
            logging.info("Controls expanded - animation and updates paused")
        else:
            self.radar.paused = False
            self.paused_for_interaction = False
            self.radar.queue_draw()
            logging.info("All sections collapsed - animation and updates resumed")
    
    def on_location_expanded(self, expander, param):
        """Pause/resume animation and updates when location section is toggled."""
        # Check if ANY expander is open
        any_expanded = (self.controls_expander.get_expanded() or 
                       self.location_expander.get_expanded())
        
        if any_expanded:
            self.radar.paused = True
            self.paused_for_interaction = True
            logging.info("Location settings expanded - animation and updates paused")
        else:
            self.radar.paused = False
            self.paused_for_interaction = False
            self.radar.queue_draw()
            logging.info("All sections collapsed - animation and updates resumed")
    
    def on_location_preset_changed(self, dropdown, param):
        """Update lat/lon fields when preset location is selected."""
        selected = dropdown.get_selected()
        location_name = self.location_keys[selected]
        lat, lon = PRESET_LOCATIONS[location_name]
        self.lat_entry.set_text(str(lat))
        self.lon_entry.set_text(str(lon))
        
        # Update current location name for display
        with data_lock:
            plane_data['current_location_name'] = location_name
    
    def on_apply_location_settings(self, button):
        """Apply location and API credential changes."""
        global MY_LATITUDE, MY_LONGITUDE, OPENSKY_CLIENT_ID, OPENSKY_CLIENT_SECRET
        
        try:
            # Parse and validate coordinates
            new_lat = float(self.lat_entry.get_text())
            new_lon = float(self.lon_entry.get_text())
            
            if not (-90 <= new_lat <= 90):
                logging.error("Invalid latitude (must be between -90 and 90)")
                return
            if not (-180 <= new_lon <= 180):
                logging.error("Invalid longitude (must be between -180 and 180)")
                return
            
            # Update global coordinates
            MY_LATITUDE = new_lat
            MY_LONGITUDE = new_lon
            
            # Check if coordinates match a preset location
            location_name = "Custom Location"
            for preset_name, (preset_lat, preset_lon) in PRESET_LOCATIONS.items():
                if (abs(new_lat - preset_lat) < 0.0001 and 
                    abs(new_lon - preset_lon) < 0.0001):
                    location_name = preset_name
                    break
            
            # Update API credentials
            new_client_id = self.client_id_entry.get_text()
            new_client_secret = self.client_secret_entry.get_text()
            
            OPENSKY_CLIENT_ID = new_client_id
            OPENSKY_CLIENT_SECRET = new_client_secret
            
            # Save credentials to config file
            config = load_config()
            config['opensky_client_id'] = new_client_id
            config['opensky_client_secret'] = new_client_secret
            save_config(config)
            
            # Force OAuth token refresh
            oauth_token['access_token'] = None
            oauth_token['expires_at'] = None
            
            logging.info(f"Location updated to: {MY_LATITUDE}, {MY_LONGITUDE}")
            logging.info("API credentials updated and saved to config")
            
            # Clear existing data to force fresh fetch
            with data_lock:
                plane_data['all_planes'] = []
                plane_data['nearby_planes'] = []
                plane_data['plane_history'] = {}
                plane_data['alerted_planes'] = set()
                plane_data['current_location_name'] = location_name
            
            # Trigger immediate data fetch
            self.last_data_update = datetime.now() - timedelta(seconds=100)
            
            self.radar.queue_draw()
            
        except ValueError:
            logging.error("Invalid latitude or longitude format")
    
    def on_detect_location(self, button):
        """Detect current location using IP geolocation."""
        # Disable button and show loading state
        button.set_sensitive(False)
        button.set_label("Detecting...")
        
        def detect_in_background():
            """Run detection in background thread."""
            lat, lon, location_name = detect_location()
            
            # Update UI in main thread
            GLib.idle_add(self.on_location_detected, lat, lon, location_name, button)
        
        # Run detection in background thread
        detect_thread = Thread(target=detect_in_background, daemon=True)
        detect_thread.start()
    
    def on_location_detected(self, lat, lon, location_name, button):
        """
        Handle detected location result.
        
        Args:
            lat: Detected latitude
            lon: Detected longitude
            location_name: Detected location name
            button: The detect button to re-enable
        """
        # Re-enable button
        button.set_sensitive(True)
        button.set_label("Detect My Location")
        
        if lat is not None and lon is not None:
            # Update entry fields with detected location
            self.lat_entry.set_text(str(lat))
            self.lon_entry.set_text(str(lon))
            
            logging.info(f"Location detected and populated: {location_name}")
            
            # Show success message in status (you could also use a toast notification)
            with data_lock:
                plane_data['status_message'] = f'Location detected: {location_name}'
        else:
            logging.error("Failed to detect location")
            
            # Show error message
            with data_lock:
                plane_data['status_message'] = 'Location detection failed'
        
        return False  # Don't repeat
    
    def on_refresh_credits(self, button):
        """Force an immediate API call to refresh credit information."""
        def refresh_in_background():
            logging.info("Manual credit refresh triggered")
            # Make a lightweight API call to get fresh credit info
            data = get_nearby_planes(self.radar.radar_radius)
            if data:
                logging.info("Credits refreshed successfully")
                # Update the display
                GLib.idle_add(self.update_credits_display)
            else:
                logging.error("Failed to refresh credits")
        
        # Run in background thread
        Thread(target=refresh_in_background, daemon=True).start()
        
        # Update button state
        button.set_sensitive(False)
        button.set_label("Refreshing...")
        
        # Re-enable after 3 seconds
        def re_enable():
            button.set_sensitive(True)
            button.set_label("Refresh Now")
            return False
        GLib.timeout_add(3000, re_enable)
    
    def update_credits_display(self):
        """Update the credits status label in the UI with color coding."""
        if hasattr(self, 'credits_status_label'):
            with data_lock:
                credits = plane_data.get('api_credits')
                check_interval = plane_data.get('check_interval', DEFAULT_CHECK_INTERVAL)
            
            if credits is not None:
                # Simple display - just show credits remaining
                status = f"{credits} remaining"
                
                # Color code based on update interval (consumption rate)
                if check_interval >= 60:
                    # Slow (60s) - Green (low consumption)
                    markup = f'<span foreground="#4ade80">{status}</span>'
                elif check_interval >= 30:
                    # Normal (30s) - Yellow/Amber (moderate consumption)
                    markup = f'<span foreground="#fbbf24">{status}</span>'
                else:
                    # Fast (15s) - Red (high consumption, may exceed daily limit)
                    markup = f'<span foreground="#ef4444">{status}</span>'
                
                self.credits_status_label.set_markup(markup)
            else:
                self.credits_status_label.set_text("Not available")
        
        return False  # Don't repeat
    
    def periodic_credits_update(self):
        """Periodically update credits display (called every 30s)."""
        # Stop timer if it was removed during cleanup
        if self.credits_timer_id is None:
            return False
        
        self.update_credits_display()
        return True  # Continue repeating
    
    def on_set_default_location(self, button):
        """Save current coordinates as default location."""
        try:
            # Get current coordinates from entry fields
            lat = float(self.lat_entry.get_text())
            lon = float(self.lon_entry.get_text())
            
            # Validate coordinates
            if not (-90 <= lat <= 90):
                logging.error("Invalid latitude for default")
                return
            if not (-180 <= lon <= 180):
                logging.error("Invalid longitude for default")
                return
            
            # Save to config file
            config = load_config()
            config['default_latitude'] = lat
            config['default_longitude'] = lon
            save_config(config)
            
            logging.info(f"Default location saved: {lat}, {lon}")
            
            # Show confirmation
            with data_lock:
                plane_data['status_message'] = f'Default location saved'
            
        except ValueError:
            logging.error("Invalid coordinates for default location")
    
    def on_interval_changed(self, button, seconds):
        """Handle update interval change (Fast/Normal/Slow)."""
        if not button.get_active():
            return
        
        # Update check interval
        with data_lock:
            plane_data['check_interval'] = seconds
        
        # Reset sweep timer to restart from 12 o'clock
        self.sweep_start_time = datetime.now()
        self.last_data_update = datetime.now()
        
        logging.info(f"Update interval changed to {seconds}s")
        
        # Redraw radar if it exists
        if hasattr(self, 'radar'):
            self.radar.queue_draw()
    
    def on_plane_list_enter(self, controller, x, y):
        """Pause animation and updates when mouse enters plane list."""
        self.radar.paused = True
        self.paused_for_interaction = True
        logging.info("Mouse over plane list - animation and updates paused")
    
    def on_plane_list_leave(self, controller):
        """Resume animation and updates when mouse leaves plane list."""
        # Only resume if no expanders are open
        any_expander_open = (self.controls_expander.get_expanded() or 
                            self.location_expander.get_expanded())
        
        if not any_expander_open:
            self.radar.paused = False
            self.paused_for_interaction = False
            self.radar.queue_draw()
            logging.info("Mouse left plane list - animation and updates resumed")
        else:
            logging.info("Mouse left plane list - keeping paused (expanders still open)")
    
    def on_plane_row_clicked(self, listbox, row):
        """Open FlightRadar24 page for clicked aircraft."""
        import webbrowser
        
        if hasattr(row, 'plane_data'):
            callsign = row.plane_data['callsign']
            icao24 = row.plane_data['icao24']
            
            # Build FlightRadar24 URL (prefer callsign, fallback to ICAO24)
            if callsign and callsign != "Unknown":
                url = f"https://www.flightradar24.com/{callsign}"
            elif icao24:
                url = f"https://www.flightradar24.com/data/aircraft/{icao24}"
            else:
                logging.warning("No valid identifier to open FlightRadar24")
                return
            
            logging.info(f"Opening FlightRadar24 for {callsign}: {url}")
            webbrowser.open(url)
    
    def update_plane_list(self):
        """Update the aircraft list display with current nearby planes."""
        # OPT #4: Clear existing list items efficiently
        try:
            # GTK4 has remove_all() method
            self.plane_list.remove_all()
        except AttributeError:
            # Fallback for older GTK versions
            while True:
                row = self.plane_list.get_row_at_index(0)
                if row is None:
                    break
                self.plane_list.remove(row)
        
        # Get current nearby planes data
        with data_lock:
            nearby = plane_data['nearby_planes'].copy()
        
        # Apply show_unknown filter at display layer
        if not self.radar.show_unknown:
            nearby = [p for p in nearby if p.get('altitude') is not None]
        
        # Show message if no aircraft
        if not nearby:
            label = Gtk.Label(label="No aircraft within alert radius")
            label.set_margin_top(20)
            label.set_margin_bottom(20)
            self.plane_list.append(label)
            return
        
        # Create row for each nearby aircraft (sorted by distance)
        for i, plane in enumerate(sorted(nearby, key=lambda x: x.get('distance', 999))):
            row = Adw.ActionRow()
            
            # Extract aircraft data
            callsign = plane.get('callsign', FORMAT_UNKNOWN)[:10]
            icao24 = plane.get('icao24', '')
            dist = plane.get('distance', 0)
            alt = plane.get('altitude')
            # OPT #5: Use pre-defined format strings
            alt_str = FORMAT_ALTITUDE.format(meters_to_feet(alt)) if alt else FORMAT_UNKNOWN
            
            # Convert velocity from m/s to knots
            velocity = plane.get('velocity')
            speed_str = FORMAT_SPEED.format(velocity * 1.944) if velocity else FORMAT_UNKNOWN
            
            # Build display strings
            title = f"{i+1}. {callsign}"
            subtitle = FORMAT_DISTANCE.format(dist) + f"  •  {alt_str}  •  {speed_str}"
            
            # Add route information if available
            details = plane.get('details')
            if details:
                route_parts = []
                if 'origin' in details:
                    route_parts.append(get_airport_name(details['origin']))
                if 'destination' in details:
                    route_parts.append(get_airport_name(details['destination']))
                
                if route_parts:
                    subtitle += f"\n{' → '.join(route_parts)}"
                
                if 'aircraft' in details:
                    subtitle += f"\n{details['aircraft']}"
            
            row.set_title(title)
            row.set_subtitle(subtitle)
            
            # Make row clickable and store plane data
            row.set_activatable(True)
            row.plane_data = {'callsign': callsign, 'icao24': icao24}
            
            self.plane_list.append(row)
    
    def update_animation(self):
        """
        Update animation and UI (called every ~16ms for 60 FPS).
        
        Returns:
            bool: True to continue timer, False to stop
        """
        # Stop timer if it was removed during cleanup
        if self.animation_timer_id is None:
            return False
        
        # Get current state
        with data_lock:
            last_update = plane_data.get('last_update')
            check_interval = plane_data.get('check_interval', DEFAULT_CHECK_INTERVAL)
        
        # Always update sweep animation (even before first data fetch)
        if not self.paused_for_interaction:
            # Update sweep angle (continuous, never resets)
            total_elapsed = (datetime.now() - self.sweep_start_time).total_seconds()
            self.radar.update_sweep(total_elapsed % check_interval, check_interval)
        
        # Update countdown only if we have data
        if last_update:
            # Update data timestamp for countdown
            if last_update > self.last_data_update:
                self.last_data_update = last_update
            
            # Update countdown status message
            data_elapsed = (datetime.now() - self.last_data_update).total_seconds()
            remaining = check_interval - data_elapsed
            if remaining > 0:
                with data_lock:
                    plane_data['status_message'] = f'Next update in {int(remaining)}s'
            else:
                with data_lock:
                    plane_data['status_message'] = 'Updating...'
        else:
            # No data yet - show connecting message
            with data_lock:
                if plane_data.get('opensky_status') == 'connecting':
                    plane_data['status_message'] = 'Connecting to OpenSky...'
                elif plane_data.get('opensky_status') == 'down':
                    plane_data['status_message'] = 'OpenSky unavailable'
                else:
                    plane_data['status_message'] = 'Waiting for first update...'
        
        return True  # Continue timer
    
    def start_data_fetcher(self):
        """Start background thread for fetching aircraft data."""
        
        def fetch_details_async(planes_to_fetch, radar_radius):
            """
            Fetch flight details asynchronously without blocking.
            
            Runs in a separate thread to avoid blocking the main UI update.
            """
            if not planes_to_fetch:
                return
            
            try:
                # Fetch details in parallel using thread pool
                with ThreadPoolExecutor(max_workers=5) as executor:
                    updated_planes = list(executor.map(
                        lambda p: fetch_plane_details(p, radar_radius),
                        planes_to_fetch
                    ))
                
                # Update plane data with fetched details
                with data_lock:
                    for updated_plane in updated_planes:
                        callsign = updated_plane['callsign']
                        # Find and update in nearby_planes list
                        for i, plane in enumerate(plane_data['nearby_planes']):
                            if plane['callsign'] == callsign:
                                plane_data['nearby_planes'][i] = updated_plane
                                break
                
                # Trigger UI update
                GLib.idle_add(self.update_plane_list)
                GLib.idle_add(self.radar.queue_draw)
                logging.info(f"Fetched details for {len(updated_planes)} planes")
            except Exception as e:
                logging.error(f"Error fetching flight details: {e}")
        
        def fetch_data():
            """
            Main data fetching loop (runs in background thread).
            
            Fetches aircraft data from OpenSky Network at regular intervals
            and triggers detail fetching for nearby aircraft.
            """
            import time
            while True:
                try:
                    # Skip update if paused for user interaction
                    if self.paused_for_interaction:
                        time.sleep(1)
                        continue
                    
                    # Get current check interval
                    with data_lock:
                        check_interval = plane_data.get('check_interval', 
                                                       DEFAULT_CHECK_INTERVAL)
                    
                    # Fetch aircraft data from OpenSky Network
                    data = get_nearby_planes(self.radar.radar_radius)
                    
                    if data and 'states' in data:
                        # Always update last_update timestamp, even if no aircraft
                        all_planes = []
                        nearby_planes = []
                        
                        # Process aircraft if any exist
                        if data['states']:
                            # Process each aircraft state vector
                            for state in data['states']:
                                # OPT #1: Calculate distance once here, cache in plane dict
                                lat, lon = state[6], state[5]
                                distance = None
                                if lat and lon:
                                    distance = get_distance_miles(
                                        MY_LATITUDE, MY_LONGITUDE, lat, lon
                                    )
                                
                                plane = {
                                    'callsign': state[1].strip() if state[1] else "Unknown",
                                    'icao24': state[0],
                                    'origin_country': state[2],
                                    'latitude': lat,
                                    'longitude': lon,
                                    'altitude': state[7],
                                    'on_ground': state[8],
                                    'velocity': state[9],  # m/s ground speed
                                    'true_track': state[10],  # heading in degrees
                                    'vertical_rate': state[11],
                                    'heading': state[10],  # alias for consistency
                                    'distance': distance,  # Cached distance calculation
                                }
                                
                                all_planes.append(plane)
                                
                                # Check if within alert radius using cached distance
                                if distance and distance <= self.radar.alert_radius:
                                    nearby_planes.append(plane)
                                    
                                    # Trigger alerts for new aircraft
                                    callsign = plane['callsign']
                                    if callsign not in plane_data['alerted_planes']:
                                            # Sound alert
                                            if self.sound_switch.get_active():
                                                GLib.idle_add(self.play_alert)
                                            
                                            # Desktop notification
                                            if self.notifications_switch.get_active():
                                                GLib.idle_add(self.show_notification, plane)
                                            
                                            plane_data['alerted_planes'].add(callsign)
                        
                        # Update position history and clean up stale entries (thread-safe)
                        with data_lock:
                            # Append new positions for all planes in radar range
                            # OPT #1: Use cached distance instead of recalculating
                            for plane in all_planes:
                                dist = plane.get('distance')
                                if dist and dist <= self.radar.radar_radius:
                                    callsign = plane['callsign']
                                    if callsign and callsign != "Unknown":
                                        if callsign not in plane_data['plane_history']:
                                            plane_data['plane_history'][callsign] = []
                                        
                                        plane_data['plane_history'][callsign].append(
                                            (plane['latitude'], plane['longitude'],
                                             datetime.now())
                                        )
                                        # Keep only last N positions
                                        plane_data['plane_history'][callsign] = \
                                            plane_data['plane_history'][callsign][
                                                    -MAX_HISTORY_POSITIONS:
                                                ]
                            
                            # Remove old position history (>5 minutes)
                            current_time = datetime.now()
                            to_remove = [
                                cs for cs, hist in plane_data['plane_history'].items()
                                if hist and
                                (current_time - hist[-1][2]).total_seconds() > 300
                            ]
                            for cs in to_remove:
                                del plane_data['plane_history'][cs]
                        
                        # Update global data immediately
                        with data_lock:
                            plane_data['all_planes'] = all_planes
                            plane_data['nearby_planes'] = nearby_planes
                            plane_data['last_update'] = datetime.now()
                            current_interval = plane_data.get('check_interval', 
                                                             DEFAULT_CHECK_INTERVAL)
                            plane_data['status_message'] = \
                                f'Next update in {current_interval}s'
                            # Clean up alert tracking (keep only planes still present and nearby)
                            nearby_cs = {p['callsign'] for p in nearby_planes}
                            all_cs = {p['callsign'] for p in all_planes}
                            plane_data['alerted_planes'] &= (all_cs & nearby_cs)
                        
                        # Trigger UI update
                        GLib.idle_add(self.update_plane_list)
                        GLib.idle_add(self.radar.queue_draw)
                        
                        # Fetch flight details asynchronously (non-blocking)
                        if FETCH_FLIGHT_DETAILS and nearby_planes:
                            planes_copy = [p.copy() for p in nearby_planes]
                            detail_thread = Thread(
                                target=fetch_details_async,
                                args=(planes_copy, self.radar.radar_radius),
                                daemon=True
                            )
                            detail_thread.start()
                        
                        # Clean up old cache entries periodically
                        cleanup_flight_details_cache()
                        
                    else:
                        with data_lock:
                            plane_data['status_message'] = 'No aircraft data available'
                        GLib.idle_add(self.radar.queue_draw)
                    
                    # Sleep for current check interval
                    with data_lock:
                        sleep_time = plane_data.get('check_interval', 
                                                    DEFAULT_CHECK_INTERVAL)
                    time.sleep(sleep_time)
                    
                except Exception as e:
                    logging.error(f"Data fetch error: {e}", exc_info=True)
                    with data_lock:
                        sleep_time = plane_data.get('check_interval', 
                                                    DEFAULT_CHECK_INTERVAL)
                    time.sleep(sleep_time)
        
        # Start background thread
        thread = Thread(target=fetch_data, daemon=True)
        thread.start()
        
        # Start status indicator update timer
        GLib.timeout_add_seconds(1, self.update_status_indicators)
        return False  # Don't repeat timeout_add from this function
    
    def play_alert(self):
        """Play sound alert for new aircraft (in background thread)."""
        def play_sound():
            import subprocess
            try:
                subprocess.run(
                    ['paplay', '/usr/share/sounds/freedesktop/stereo/message.oga'],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL
                )
            except (FileNotFoundError, subprocess.SubprocessError, OSError) as e:
                logging.debug(f'Sound/notification failed: {e}')
        
        # Play in background thread to avoid UI freeze
        sound_thread = Thread(target=play_sound, daemon=True)
        sound_thread.start()
    
    def update_status_indicators(self):
        """
        Update API status text based on current status.
        Called every second by GLib.timeout_add_seconds.
        """
        with data_lock:
            opensky_status = plane_data.get('opensky_status', 'unknown')
            opensky_error = plane_data.get('opensky_error', '')
            flightradar_status = plane_data.get('flightradar_status', 'unknown')
            flightradar_error = plane_data.get('flightradar_error', '')
        
        # Update OpenSky status text
        if opensky_status == 'ok':
            self.opensky_status_row.set_subtitle("✅ Connected")
        elif opensky_status == 'down':
            self.opensky_status_row.set_subtitle(f"❌ {opensky_error}")
        elif opensky_status == 'no_credentials':
            self.opensky_status_row.set_subtitle("⚠️ Not configured")
        elif opensky_status == 'connecting':
            self.opensky_status_row.set_subtitle("⏳ Connecting...")
        
        # Update FlightRadar24 status text
        if flightradar_status == 'ok':
            self.flightradar_status_row.set_subtitle("✅ Available")
        elif flightradar_status == 'unavailable':
            self.flightradar_status_row.set_subtitle(f"❌ {flightradar_error}")
        elif flightradar_status == 'rate_limited':
            self.flightradar_status_row.set_subtitle("⚠️ Rate limited")
        elif flightradar_status == 'fetching':
            self.flightradar_status_row.set_subtitle("⏳ Fetching...")
        elif flightradar_status == 'unknown':
            self.flightradar_status_row.set_subtitle("Route details")
        
        return True  # Continue calling this function every second
    
    def show_notification(self, plane):
        """
        Show desktop notification for new aircraft.
        
        Args:
            plane: Dictionary containing aircraft data
        """
        def send_notification():
            import subprocess
            try:
                # Build notification message
                callsign = plane.get('callsign', 'Unknown')
                distance = plane.get('distance', 0)
                altitude = plane.get('altitude')
                
                # Format altitude
                if altitude:
                    alt_feet = meters_to_feet(altitude)
                    alt_str = f"{alt_feet:,.0f} ft" if alt_feet else "Unknown altitude"
                else:
                    alt_str = "Unknown altitude"
                
                # Get route info if available
                details = plane.get('details')
                route_str = ""
                if details:
                    route_parts = []
                    if details.get('origin'):
                        route_parts.append(get_airport_name(details['origin']))
                    if details.get('destination'):
                        route_parts.append(get_airport_name(details['destination']))
                    if route_parts:
                        route_str = f"\n{' → '.join(route_parts)}"
                
                # Build notification body
                body = f"{callsign} - {distance:.1f} mi away\\n{alt_str}{route_str}"
                
                # Use D-Bus directly for better GNOME integration
                # This ensures popup and visual indicators work
                subprocess.run(
                    ['gdbus', 'call', '--session',
                     '--dest=org.freedesktop.Notifications',
                     '--object-path=/org/freedesktop/Notifications',
                     '--method=org.freedesktop.Notifications.Notify',
                     'POAS',  # app_name
                     '0',  # replaces_id
                     'airplane-mode-symbolic',  # app_icon
                     'Aircraft Overhead',  # summary
                     body,  # body
                     '[]',  # actions
                     '{"urgency": <byte 2>}',  # hints (2 = critical)
                     '5000'],  # timeout (5 seconds)
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL
                )
                
                logging.info(f"Desktop notification sent for {callsign}")
                
            except Exception as e:
                logging.error(f"Failed to send notification: {e}")
        
        # Send notification in background thread
        notify_thread = Thread(target=send_notification, daemon=True)
        notify_thread.start()

class PlaneTrackerApp(Adw.Application):
    """Main GTK application class."""
    
    def __init__(self):
        """Initialize the GTK application."""
        # Application ID must match desktop file name (minus .desktop extension)
        # Desktop file: poas.desktop -> Application ID: poas
        super().__init__(application_id='poas')
        
    def do_activate(self):
        """Create and present the main window."""
        win = PlaneTrackerWindow(application=self)
        win.present()

# ===== MAIN ENTRY POINT =====

if __name__ == "__main__":
    # Parse command line arguments
    parser = argparse.ArgumentParser(
        description='POAS - Plane Overhead Alert System v1.0',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog='''
Examples:
  %(prog)s              Run normally (logs to file only)
  %(prog)s --verbose    Run with console output (logs to file + terminal)
  %(prog)s -v           Same as --verbose

For more information, see README.md
        '''
    )
    parser.add_argument(
        '-v', '--verbose',
        action='store_true',
        help='Enable verbose output to terminal (in addition to poas.log)'
    )
    args = parser.parse_args()
    
    # Configure logging based on verbose flag
    handlers = [logging.FileHandler(LOG_FILE)]
    if args.verbose:
        # Add console handler for verbose mode
        console_handler = logging.StreamHandler(sys.stdout)
        console_handler.setFormatter(logging.Formatter('%(asctime)s - %(levelname)s - %(message)s'))
        handlers.append(console_handler)
        print("POAS v1.0 - Verbose mode enabled")
        print(f"Logging to: {LOG_FILE} + terminal")
        print("=" * 70)
    
    logging.basicConfig(
        level=logging.DEBUG,
        format='%(asctime)s - %(levelname)s - %(message)s',
        handlers=handlers,
        force=True
    )
    
    logging.info("=" * 70)
    logging.info("POAS v1.0 Starting")
    logging.info("=" * 70)
    
    # Load configuration (API credentials and state)
    config = load_config()

    # Modify module-level globals
    import __main__
    
    # Load API credentials from config (module-level variables)
    __main__.OPENSKY_CLIENT_ID = config.get('opensky_client_id', '')
    __main__.OPENSKY_CLIENT_SECRET = config.get('opensky_client_secret', '')
    
    # Load default location from config (or use hardcoded fallback)
    __main__.MY_LATITUDE = config.get('default_latitude', 53.020846)
    __main__.MY_LONGITUDE = config.get('default_longitude', -1.333552)
    
    # Restore saved state
    if config.get('api_credits_reset'):
        plane_data['api_credits_reset'] = config['api_credits_reset']
        logging.info(f"Restored credits reset time from config")
    
    # Check if credentials are configured
    if not OPENSKY_CLIENT_ID or not OPENSKY_CLIENT_SECRET:
        print("\n" + "="*70)
        print("OPENSKY NETWORK API CREDENTIALS NOT CONFIGURED")
        print("="*70)
        print(f"\nPlease edit the config file and add your credentials:")
        print(f"  {CONFIG_FILE}")
        print("\nThe file should look like this:")
        print("""
{
  "opensky_client_id": "your-email@example.com-api-client",
  "opensky_client_secret": "your-secret-key-here",
  "api_credits_reset": null
}
""")
        print("\nYou can get API credentials from:")
        print("  https://opensky-network.org/")
        print("\n" + "="*70 + "\n")
        sys.exit(1)
    
    app = PlaneTrackerApp()
    app.run([sys.argv[0]])  # Only pass program name, not our custom args
