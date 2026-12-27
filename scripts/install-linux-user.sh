#!/usr/bin/env bash
set -euo pipefail

APP_NAME="Echo Echo"
APP_ID="io.github.navee.echo"
BIN_NAME="echo-echo"
OLD_BIN_NAMES=("echo-pet" "echo-assistant")
PACKAGE_CMD="echo-echo"
GNOME_SHORTCUT_PATH="/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/echo-echo-toggle/"
GNOME_SHORTCUT_BINDING="<Primary><Alt>v"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"

UV_BIN="${UV_BIN:-}"
if [[ -z "${UV_BIN}" ]]; then
  if ! UV_BIN="$(command -v uv)"; then
    echo "uv was not found. Install it first: https://docs.astral.sh/uv/getting-started/installation/" >&2
    exit 1
  fi
fi

USER_BIN_DIR="${HOME}/.local/bin"
APPLICATIONS_DIR="${HOME}/.local/share/applications"
ICON_DIR="${HOME}/.local/share/icons/hicolor/scalable/apps"
AUTOSTART_DIR="${HOME}/.config/autostart"
LAUNCHER_PATH="${USER_BIN_DIR}/${BIN_NAME}"
DESKTOP_PATH="${APPLICATIONS_DIR}/${APP_ID}.desktop"
AUTOSTART_PATH="${AUTOSTART_DIR}/${APP_ID}.desktop"
ICON_PATH="${ICON_DIR}/${BIN_NAME}.svg"
SOURCE_ICON="${PROJECT_DIR}/voice_assistant/assets/icons/download.svg"

mkdir -p "${USER_BIN_DIR}" "${APPLICATIONS_DIR}" "${ICON_DIR}" "${AUTOSTART_DIR}"

echo
echo "========================================"
echo " Echo Echo User Installer"
echo "========================================"
echo

echo "- Syncing Python dependencies with uv..."
cd "${PROJECT_DIR}"
"${UV_BIN}" sync

echo "- Creating launcher"
printf '  %-12s %s\n' "Path:" "${LAUNCHER_PATH}"
cat > "${LAUNCHER_PATH}" <<'LAUNCHER_EOF'
#!/usr/bin/env bash
cd "__PROJECT_DIR__"
LOG_DIR="${XDG_STATE_HOME:-$HOME/.local/state}/echo/logs"
mkdir -p "${LOG_DIR}"
LOG_FILE="${LOG_DIR}/launcher.log"

if [[ "${1:-}" == "toggle" || "${1:-}" == "quit" ]]; then
  ECHO_ECHO_SKIP_APP_BANNER=1 "__UV_BIN__" run __PACKAGE_CMD__ "$@" >> "${LOG_FILE}" 2>&1
  exit $?
fi

if [[ -f "${LOG_FILE}" ]]; then
  READY_OFFSET="$(wc -c < "${LOG_FILE}" 2>/dev/null || printf "0")"
  READY_OFFSET=$((READY_OFFSET + 1))
else
  READY_OFFSET=1
fi

if command -v setsid >/dev/null 2>&1; then
  setsid env ECHO_ECHO_SKIP_APP_BANNER=1 "__UV_BIN__" run __PACKAGE_CMD__ "$@" >> "${LOG_FILE}" 2>&1 &
  APP_PID=$!
else
  ECHO_ECHO_SKIP_APP_BANNER=1 nohup "__UV_BIN__" run __PACKAGE_CMD__ "$@" >> "${LOG_FILE}" 2>&1 &
  APP_PID=$!
fi

CPU_NAME="$(awk -F: '/model name/ {gsub(/^[ \t]+/, "", $2); print $2; exit}' /proc/cpuinfo 2>/dev/null)"
if [ -z "${CPU_NAME}" ]; then
  CPU_NAME="Unknown CPU"
fi

GPU_NAME=""
if command -v nvidia-smi >/dev/null 2>&1; then
  GPU_NAME="$(nvidia-smi --query-gpu=name --format=csv,noheader,nounits 2>/dev/null | head -n 1)"
fi
if [ -z "${GPU_NAME}" ]; then
  GPU_NAME="CPU mode ready"
fi

wait_for_status() {
  local attempt
  APP_STATUS="INITIALIZING"

  for attempt in 1 2 3 4 5 6 7 8; do
    if ! kill -0 "${APP_PID}" 2>/dev/null; then
      APP_STATUS="ERROR"
      return
    fi

    if tail -c +"${READY_OFFSET}" "${LOG_FILE}" 2>/dev/null | grep -q "System tray icon visible"; then
      APP_STATUS="ACTIVATED"
      return
    fi

    sleep 0.1
  done
}

wait_for_status
BANNER_ARGS=(
  --status "${APP_STATUS}"
  --cpu "${CPU_NAME}"
  --gpu "${GPU_NAME}"
  --animate
)
if [[ "${XDG_SESSION_TYPE:-}" == "wayland" || -n "${WAYLAND_DISPLAY:-}" ]]; then
  BANNER_ARGS+=(--hotkey "Ctrl+Alt+V")
fi
"__UV_BIN__" run python -m voice_assistant.cli_banner "${BANNER_ARGS[@]}"

LAUNCHER_EOF
sed -i \
  -e "s|__PROJECT_DIR__|${PROJECT_DIR}|g" \
  -e "s|__UV_BIN__|${UV_BIN}|g" \
  -e "s|__PACKAGE_CMD__|${PACKAGE_CMD}|g" \
  "${LAUNCHER_PATH}"
chmod +x "${LAUNCHER_PATH}"
for OLD_BIN_NAME in "${OLD_BIN_NAMES[@]}"; do
  rm -f "${USER_BIN_DIR}/${OLD_BIN_NAME}" "${ICON_DIR}/${OLD_BIN_NAME}.png"
done
rm -f "${HOME}/.local/share/icons/hicolor/256x256/apps/${BIN_NAME}.png"

if [[ -f "${SOURCE_ICON}" ]]; then
  echo "- Installing icon"
  printf '  %-12s %s\n' "Path:" "${ICON_PATH}"
  cp "${SOURCE_ICON}" "${ICON_PATH}"
fi

echo "- Creating desktop entry"
printf '  %-12s %s\n' "Path:" "${DESKTOP_PATH}"
cat > "${DESKTOP_PATH}" <<EOF
[Desktop Entry]
Type=Application
Name=${APP_NAME}
Comment=Voice transcription to clipboard
Exec=${LAUNCHER_PATH}
Icon=${BIN_NAME}
Terminal=false
Categories=Utility;Accessibility;
StartupNotify=false
EOF

if command -v desktop-file-validate >/dev/null 2>&1; then
  desktop-file-validate "${DESKTOP_PATH}"
fi

if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database "${APPLICATIONS_DIR}" >/dev/null 2>&1 || true
fi

is_wayland_session() {
  [[ "${XDG_SESSION_TYPE:-}" == "wayland" || -n "${WAYLAND_DISPLAY:-}" ]]
}

can_install_gnome_shortcut() {
  local writable

  command -v gsettings >/dev/null 2>&1 || return 1
  writable="$(gsettings writable org.gnome.settings-daemon.plugins.media-keys custom-keybindings 2>/dev/null || true)"
  [[ "${writable}" == "true" ]]
}

install_gnome_shortcut() {
  local shortcut_ref="'${GNOME_SHORTCUT_PATH}'"
  local current_shortcuts
  local updated_shortcuts

  current_shortcuts="$(gsettings get org.gnome.settings-daemon.plugins.media-keys custom-keybindings)"
  if [[ "${current_shortcuts}" != *"${GNOME_SHORTCUT_PATH}"* ]]; then
    if [[ "${current_shortcuts}" == "@as []" || "${current_shortcuts}" == "[]" ]]; then
      updated_shortcuts="[${shortcut_ref}]"
    else
      updated_shortcuts="${current_shortcuts%]}"
      updated_shortcuts="${updated_shortcuts}, ${shortcut_ref}]"
    fi
    gsettings set org.gnome.settings-daemon.plugins.media-keys custom-keybindings \
      "${updated_shortcuts}"
  fi

  gsettings set \
    "org.gnome.settings-daemon.plugins.media-keys.custom-keybinding:${GNOME_SHORTCUT_PATH}" \
    name "${APP_NAME} Toggle"
  gsettings set \
    "org.gnome.settings-daemon.plugins.media-keys.custom-keybinding:${GNOME_SHORTCUT_PATH}" \
    command "${LAUNCHER_PATH} toggle"
  gsettings set \
    "org.gnome.settings-daemon.plugins.media-keys.custom-keybinding:${GNOME_SHORTCUT_PATH}" \
    binding "${GNOME_SHORTCUT_BINDING}"
}

maybe_prompt_gnome_shortcut() {
  local reply

  if ! is_wayland_session; then
    return
  fi

  echo
  echo "Wayland hotkey setup"
  echo "---------------------"
  echo "Echo Echo cannot capture app-level global hotkeys directly on Wayland."
  echo "A GNOME custom shortcut is the reliable setup."
  printf '  %-12s %s\n' "Shortcut:" "Ctrl+Alt+V"
  printf '  %-12s %s\n' "Command:" "${LAUNCHER_PATH} toggle"
  echo

  if ! can_install_gnome_shortcut; then
    echo "GNOME shortcut settings were not available from this terminal."
    echo "Create the shortcut manually with the command above."
    return
  fi

  if [[ ! -t 0 ]]; then
    echo "Non-interactive install detected; skipping GNOME shortcut setup."
    echo "Create the shortcut manually with the command above."
    return
  fi

  read -r -p "Create Ctrl+Alt+V GNOME shortcut for Echo Echo now? [y/N] " reply
  case "${reply}" in
    [yY]|[yY][eE][sS])
      install_gnome_shortcut
      echo "GNOME shortcut installed."
      ;;
    *)
      echo "Skipped GNOME shortcut setup."
      echo "You can add it later in Settings -> Keyboard -> Custom Shortcuts."
      ;;
  esac
}

install_autostart_entry() {
  cat > "${AUTOSTART_PATH}" <<EOF
[Desktop Entry]
Type=Application
Name=${APP_NAME}
Comment=Start Echo Echo at login
Exec=${LAUNCHER_PATH}
Icon=${BIN_NAME}
Terminal=false
Categories=Utility;Accessibility;
StartupNotify=false
X-GNOME-Autostart-enabled=true
EOF
}

maybe_prompt_autostart() {
  local reply

  echo
  echo "Startup setup"
  echo "-------------"
  echo "Echo Echo can start automatically when you log in."
  printf '  %-12s %s\n' "Autostart:" "${AUTOSTART_PATH}"
  printf '  %-12s %s\n' "Command:" "${LAUNCHER_PATH}"
  echo

  if [[ ! -t 0 ]]; then
    echo "Non-interactive install detected; skipping startup setup."
    return
  fi

  read -r -p "Start Echo Echo automatically at login? [y/N] " reply
  case "${reply}" in
    [yY]|[yY][eE][sS])
      install_autostart_entry
      echo "Startup entry installed."
      ;;
    *)
      echo "Skipped startup setup."
      ;;
  esac
}

maybe_prompt_gnome_shortcut
maybe_prompt_autostart

echo
echo "Installation complete"
echo "---------------------"
printf '  %-12s %s\n' "App:" "${APP_NAME}"
printf '  %-12s %s\n' "Launcher:" "${BIN_NAME}"
printf '  %-12s %s\n' "Command:" "${BIN_NAME}"
printf '  %-12s %s\n' "Autostart:" "$([[ -f "${AUTOSTART_PATH}" ]] && printf "enabled" || printf "disabled")"
echo
echo "Terminal commands:"
printf '  %-8s %s\n' "Linux:" "echo-echo"
echo
echo "User files:"
printf '  %-12s %s\n' "Config:" "${HOME}/.config/echo/config.json"
printf '  %-12s %s\n' "Logs:" "${HOME}/.local/state/echo/logs/"
printf '  %-12s %s\n' "Recordings:" "${HOME}/.local/share/echo/recordings/"
echo
