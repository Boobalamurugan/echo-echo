#!/usr/bin/env bash
set -euo pipefail

APP_ID="io.github.navee.echo"
BIN_NAME="echo-echo"
OLD_BIN_NAMES=("echo-pet" "echo-assistant")
GNOME_SHORTCUT_PATH="/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/echo-echo-toggle/"

USER_BIN_DIR="${HOME}/.local/bin"
APPLICATIONS_DIR="${HOME}/.local/share/applications"
AUTOSTART_DIR="${HOME}/.config/autostart"
ICON_DIR="${HOME}/.local/share/icons/hicolor/scalable/apps"
LEGACY_ICON_DIR="${HOME}/.local/share/icons/hicolor/256x256/apps"

LAUNCHER_PATH="${USER_BIN_DIR}/${BIN_NAME}"
DESKTOP_PATH="${APPLICATIONS_DIR}/${APP_ID}.desktop"
AUTOSTART_PATH="${AUTOSTART_DIR}/${APP_ID}.desktop"
ICON_PATH="${ICON_DIR}/${BIN_NAME}.svg"
LEGACY_ICON_PATH="${LEGACY_ICON_DIR}/${BIN_NAME}.png"

PURGE=false
if [[ "${1:-}" == "--purge" ]]; then
  PURGE=true
fi

echo
echo "========================================"
echo " Echo Echo User Uninstaller"
echo "========================================"
echo

# Check whether Echo Echo is installed
INSTALLED=false

if [[ -e "${LAUNCHER_PATH}" || -L "${LAUNCHER_PATH}" ||
      -e "${DESKTOP_PATH}" || -e "${ICON_PATH}" ||
      -e "${LEGACY_ICON_PATH}" || -e "${AUTOSTART_PATH}" ]]; then
  INSTALLED=true
fi

for OLD_BIN_NAME in "${OLD_BIN_NAMES[@]}"; do
  if [[ -e "${USER_BIN_DIR}/${OLD_BIN_NAME}" ||
        -L "${USER_BIN_DIR}/${OLD_BIN_NAME}" ||
        -e "${ICON_DIR}/${OLD_BIN_NAME}.svg" ||
        -e "${LEGACY_ICON_DIR}/${OLD_BIN_NAME}.png" ]]; then
    INSTALLED=true
  fi
done

if [[ "${INSTALLED}" == false ]]; then
  echo "Echo Echo was not found. Nothing to uninstall."
else
  echo "Echo Echo installation found."
  echo
  echo "Stopping running app"
  echo "--------------------"
  if [[ -x "${LAUNCHER_PATH}" ]]; then
    "${LAUNCHER_PATH}" quit >/dev/null 2>&1 || true
  fi

  sleep 0.3
  if pgrep -u "$(id -u)" -f "voice_assistant|uv run echo-echo|python.*echo-echo" \
      >/dev/null 2>&1; then
    pkill -TERM -u "$(id -u)" -f "voice_assistant|uv run echo-echo|python.*echo-echo" \
      >/dev/null 2>&1 || true
    sleep 0.3
  fi
  echo "Running app stopped if it was active."
  echo

  echo "Removing installed files"
  echo "------------------------"
  printf '  %-12s %s\n' "Launcher:" "${LAUNCHER_PATH}"
  printf '  %-12s %s\n' "Desktop:" "${DESKTOP_PATH}"
  printf '  %-12s %s\n' "Autostart:" "${AUTOSTART_PATH}"
  printf '  %-12s %s\n' "Icon:" "${ICON_PATH}"

  rm -f \
    "${LAUNCHER_PATH}" \
    "${DESKTOP_PATH}" \
    "${AUTOSTART_PATH}" \
    "${ICON_PATH}" \
    "${LEGACY_ICON_PATH}"

  for OLD_BIN_NAME in "${OLD_BIN_NAMES[@]}"; do
    rm -f \
      "${USER_BIN_DIR}/${OLD_BIN_NAME}" \
      "${ICON_DIR}/${OLD_BIN_NAME}.svg" \
      "${LEGACY_ICON_DIR}/${OLD_BIN_NAME}.png"
  done

  if command -v update-desktop-database >/dev/null 2>&1; then
    if [[ -d "${APPLICATIONS_DIR}" ]]; then
      update-desktop-database "${APPLICATIONS_DIR}" \
        >/dev/null 2>&1 || true
    fi
  fi

  echo "Installed files removed."
fi

remove_gnome_shortcut() {
  local current_shortcuts
  local updated_shortcuts

  if ! command -v gsettings >/dev/null 2>&1; then
    return
  fi

  current_shortcuts="$(gsettings get org.gnome.settings-daemon.plugins.media-keys custom-keybindings 2>/dev/null || true)"
  if [[ "${current_shortcuts}" != *"${GNOME_SHORTCUT_PATH}"* ]]; then
    return
  fi

  updated_shortcuts="$(printf '%s\n' "${current_shortcuts}" | sed \
    -e "s|'${GNOME_SHORTCUT_PATH}', ||g" \
    -e "s|, '${GNOME_SHORTCUT_PATH}'||g" \
    -e "s|'${GNOME_SHORTCUT_PATH}'||g" \
    -e "s|\\[ *\\]|@as []|")"

  gsettings set org.gnome.settings-daemon.plugins.media-keys custom-keybindings \
    "${updated_shortcuts}" >/dev/null 2>&1 || true
  gsettings reset-recursively \
    "org.gnome.settings-daemon.plugins.media-keys.custom-keybinding:${GNOME_SHORTCUT_PATH}" \
    >/dev/null 2>&1 || true

  echo "GNOME shortcut removed."
}

remove_gnome_shortcut

# Optional removal of user data
if [[ "${PURGE}" == true ]]; then
  echo
  echo "Removing user data"
  echo "------------------"
  printf '  %-12s %s\n' "Config:" "${HOME}/.config/echo"
  printf '  %-12s %s\n' "State:" "${HOME}/.local/state/echo"
  printf '  %-12s %s\n' "Data:" "${HOME}/.local/share/echo"

  echo "Removing Echo Echo user data..."

  rm -rf \
    "${HOME}/.config/echo" \
    "${HOME}/.local/state/echo" \
    "${HOME}/.local/share/echo"

  echo "Echo Echo user data removed."
else
  echo
  echo "User data kept"
  echo "--------------"
  printf '  %-12s %s\n' "Config:" "${HOME}/.config/echo"
  printf '  %-12s %s\n' "Logs:" "${HOME}/.local/state/echo/logs/"
  printf '  %-12s %s\n' "Recordings:" "${HOME}/.local/share/echo/recordings/"
  echo
  echo "To remove user data too, run:"
  echo "  scripts/uninstall-linux-user.sh --purge"
fi
echo
