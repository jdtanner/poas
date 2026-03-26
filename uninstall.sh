#!/bin/bash
#
# POAS v1.0 Uninstallation Script
#

set -e

echo "========================================"
echo "POAS v1.0 - Uninstallation Script"
echo "========================================"
echo ""

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m'

# Check if running as root
if [ "$EUID" -eq 0 ]; then
    echo -e "${RED}ERROR: Do not run this script as root!${NC}"
    echo "Run as your regular user. The script will ask for sudo when needed."
    exit 1
fi

echo "This will remove POAS and its desktop integration."
echo ""
read -p "Do you want to also remove your config and logs? [y/N] " REMOVE_CONFIG
echo ""

# Remove symlink
echo "Step 1/4: Removing command symlink..."
if [ -L /usr/local/bin/poas ]; then
    sudo rm /usr/local/bin/poas
    echo -e "${GREEN}✓ Removed /usr/local/bin/poas${NC}"
else
    echo -e "${YELLOW}⚠ Symlink not found, skipping${NC}"
fi
echo ""

# Remove desktop integration
echo "Step 2/4: Removing desktop integration..."
if [ -f "$HOME/.local/share/applications/poas.desktop" ]; then
    rm "$HOME/.local/share/applications/poas.desktop"
    update-desktop-database "$HOME/.local/share/applications/" 2>/dev/null || true
    echo -e "${GREEN}✓ Removed desktop entry${NC}"
else
    echo -e "${YELLOW}⚠ Desktop entry not found, skipping${NC}"
fi
echo ""

# Remove application directory
echo "Step 3/4: Removing application files..."
if [ -d "$HOME/apps/poas" ]; then
    rm -rf "$HOME/apps/poas"
    echo -e "${GREEN}✓ Removed ~/apps/poas${NC}"
    # Clean up ~/apps if now empty
    rmdir "$HOME/apps" 2>/dev/null && echo -e "${GREEN}✓ Removed empty ~/apps directory${NC}" || true
else
    echo -e "${YELLOW}⚠ Application directory not found, skipping${NC}"
fi
echo ""

# Optionally remove config and logs
echo "Step 4/4: Config and logs..."
if [[ "$REMOVE_CONFIG" =~ ^[Yy]$ ]]; then
    if [ -d "$HOME/.config/poas" ]; then
        rm -rf "$HOME/.config/poas"
        echo -e "${GREEN}✓ Removed ~/.config/poas${NC}"
    fi
    if [ -d "$HOME/.local/state/poas" ]; then
        rm -rf "$HOME/.local/state/poas"
        echo -e "${GREEN}✓ Removed ~/.local/state/poas${NC}"
    fi
else
    echo -e "${YELLOW}Keeping config and logs (remove manually if needed):${NC}"
    echo "  ~/.config/poas/"
    echo "  ~/.local/state/poas/"
fi
echo ""

echo "========================================"
echo -e "${GREEN}POAS has been uninstalled.${NC}"
echo "========================================"
echo ""
