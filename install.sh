#!/bin/bash
#
# POAS v1.0 Installation Script
# Installs POAS to ~/apps/poas with proper XDG directory structure
#

set -e  # Exit on error

echo "========================================"
echo "POAS v1.0 - Installation Script"
echo "========================================"
echo ""

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

# Check if running as root
if [ "$EUID" -eq 0 ]; then 
    echo -e "${RED}ERROR: Do not run this script as root!${NC}"
    echo "Run as your regular user. The script will ask for sudo when needed."
    exit 1
fi

# Detect package manager
if command -v dnf &> /dev/null; then
    PKG_MANAGER="dnf"
    INSTALL_CMD="sudo dnf install -y"
elif command -v apt &> /dev/null; then
    PKG_MANAGER="apt"
    INSTALL_CMD="sudo apt install -y"
else
    echo -e "${YELLOW}Warning: Could not detect package manager (dnf/apt)${NC}"
    echo "You may need to install dependencies manually."
    PKG_MANAGER="unknown"
fi

echo "Step 1/7: Checking for required files..."
echo ""

# Check if we're in the extracted directory
if [ ! -f "poas_v1.0.py" ] || [ ! -f "cities.json" ] || [ ! -f "airports.json" ]; then
    echo -e "${RED}ERROR: Required files not found!${NC}"
    echo ""
    echo "Please run this script from inside the extracted poas-v1.0 directory:"
    echo "  cd /path/to/poas-v1.0"
    echo "  ./install.sh"
    echo ""
    exit 1
fi

echo -e "${GREEN}✓ All required files found${NC}"
echo ""

echo "Step 2/7: Installing system dependencies..."
echo ""

if [ "$PKG_MANAGER" = "dnf" ]; then
    echo "Installing for Fedora/RHEL..."
    $INSTALL_CMD python3-gobject gtk4 libadwaita geoclue2
elif [ "$PKG_MANAGER" = "apt" ]; then
    echo "Installing for Ubuntu/Debian..."
    $INSTALL_CMD python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 geoclue-2.0
else
    echo -e "${YELLOW}Skipping system packages (unknown package manager)${NC}"
fi

echo ""
echo -e "${GREEN}✓ System dependencies installed${NC}"
echo ""

echo "Step 3/7: Installing Python packages..."
echo ""

pip install --break-system-packages requests FlightRadarAPI 2>&1 | grep -v "WARNING: Running pip"

echo ""
echo -e "${GREEN}✓ Python packages installed${NC}"
echo ""

echo "Step 4/7: Installing POAS to ~/apps/poas..."
echo ""

# Create apps directory
mkdir -p ~/apps

# Remove old installation if exists
if [ -d ~/apps/poas ]; then
    echo "Found existing installation, creating backup..."
    rm -rf ~/apps/poas.old
    mv ~/apps/poas ~/apps/poas.old
    echo "Old installation backed up to ~/apps/poas.old"
fi

# Copy files to ~/apps/poas
cp -r "$(pwd)" ~/apps/poas

# Make executable
chmod +x ~/apps/poas/poas_v1.0.py

echo -e "${GREEN}✓ POAS installed to ~/apps/poas${NC}"
echo ""

echo "Step 5/7: Creating command symlink..."
echo ""

# Remove old symlink if exists
sudo rm -f /usr/local/bin/poas

# Create new symlink
sudo ln -s "$HOME/apps/poas/poas_v1.0.py" /usr/local/bin/poas

echo -e "${GREEN}✓ Command 'poas' is now available${NC}"
echo ""

echo "Step 6/7: Installing desktop integration..."
echo ""

# Copy desktop file
cp ~/apps/poas/poas.desktop ~/.local/share/applications/

# Update desktop database
update-desktop-database ~/.local/share/applications/ 2>/dev/null || true

echo -e "${GREEN}✓ Desktop integration installed${NC}"
echo ""

echo "Step 7/7: Setting up directories..."
echo ""

# XDG directories are created automatically by POAS
# Just verify they'll be in the right place
echo "Configuration will be stored in: ~/.config/poas/"
echo "Logs will be stored in: ~/.local/state/poas/"
echo "Data files are in: ~/apps/poas/"

echo ""
echo -e "${GREEN}✓ Setup complete!${NC}"
echo ""

echo "========================================"
echo "Installation Complete!"
echo "========================================"
echo ""
echo "Next steps:"
echo ""
echo "1. Get OpenSky API credentials:"
echo "   Visit: https://opensky-network.org/"
echo "   Sign up and get your Client ID and Secret"
echo ""
echo "2. Launch POAS:"
echo "   From terminal: poas"
echo "   From app menu: Search for 'POAS'"
echo ""
echo "3. Configure on first run:"
echo "   - Enter your OpenSky credentials"
echo "   - Click 'Detect My Location' or enter manually"
echo "   - Click 'Apply Changes'"
echo ""
echo "For help:"
echo "   poas --verbose    (run with detailed output)"
echo "   cat ~/apps/poas/README.md"
echo ""
echo "Log file: ~/.local/state/poas/poas.log"
echo "Config file: ~/.config/poas/config.json"
echo ""
echo "Enjoy tracking aircraft! 🛩️"
echo ""
