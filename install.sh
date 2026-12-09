#!/usr/bin/env bash
# S-Timer — kurulum ve kaldırma
#
#   bash install.sh               kur (zaten kuruluysa güncelle ya da kaldır seçeneği sunar)
#   bash install.sh --uninstall   kaldır
#
# Uygulama kullanıcının kendi klasörüne kurulur (yönetici şifresi gerekmez); menüye ve masaüstüne
# simgesi eklenir. PySide6 sistemde yoksa internetten indirilip uygulamanın klasörüne konur ve kaldırınca
# o da silinir. Çift tıklamayla (terminalsiz) açılırsa bir terminal penceresinde yeniden başlar ki indirme
# görünsün. Yazılar uygulama gibi İngilizcedir.
set -u

APP_ID="s-timer"
APP_NAME="S-Timer"
DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
CONFIG_HOME="${XDG_CONFIG_HOME:-$HOME/.config}"
APP_DIR="$DATA_HOME/$APP_ID"
LIB_DIR="$APP_DIR/lib"            # yalnızca PySide6 internetten indirildiyse
MENU_FILE="$DATA_HOME/applications/$APP_ID.desktop"
SELF="$(readlink -f "${BASH_SOURCE[0]}")"
SRC_DIR="$(dirname "$SELF")"
PY="${PYTHON:-python3}"
HEADLESS=""                       # terminal açılamadıysa: sorular varsayılanla geçer, bildirimle haber verilir
TMP=""

if [ -t 1 ]; then
    RED=$'\e[1;38;5;203m'; ORANGE=$'\e[38;5;215m'; GREEN=$'\e[38;5;114m'; DIM=$'\e[2m'; BOLD=$'\e[1m'
    RESET=$'\e[0m'
else
    RED=""; ORANGE=""; GREEN=""; DIM=""; BOLD=""; RESET=""
fi

header() {
    printf '\n   %sS H E O L W A R E%s\n   %s%s · installer%s\n\n' "$RED" "$RESET" "$BOLD" "$APP_NAME" "$RESET"
}
step() { printf '   %s›%s %s\n' "$ORANGE" "$RESET" "$1"; }
ok()   { printf '   %s✓%s %s\n' "$GREEN" "$RESET" "$1"; }
fail() { printf '   %s✗ %s%s\n' "$RED" "$1" "$RESET" >&2; note "$1"; }
hint() { printf '     %s%s%s\n' "$DIM" "$1" "$RESET"; }

note() {  # terminal yoksa masaüstü bildirimiyle haber ver
    [ -n "$HEADLESS" ] || return 0
    command -v notify-send >/dev/null 2>&1 &&
        notify-send -a "$APP_NAME" -i system-software-install "$APP_NAME" "$1" >/dev/null 2>&1
    return 0
}

ask() {  # $1: soru, $2: varsayılan cevap
    if [ -n "$HEADLESS" ]; then REPLY="$2"; return; fi
    read -r -p "   $1" REPLY || REPLY=""
    [ -n "$REPLY" ] || REPLY="$2"
}

relaunch_in_terminal() {
    # çift tıklamayla açıldı (terminal yok): bir terminal penceresinde yeniden başla ki indirme görünsün
    [ -z "${ST_IN_TERMINAL:-}" ] || return 1
    local cmd=(env ST_IN_TERMINAL=1 bash "$SELF" "$@") t
    if command -v xdg-terminal-exec >/dev/null 2>&1; then exec xdg-terminal-exec "${cmd[@]}"; fi
    for t in konsole gnome-terminal ptyxis kgx xfce4-terminal mate-terminal alacritty kitty foot wezterm \
             tilix lxterminal qterminal xterm x-terminal-emulator; do
        command -v "$t" >/dev/null 2>&1 || continue
        case "$t" in
            gnome-terminal|ptyxis|kgx) exec "$t" -- "${cmd[@]}" ;;
            xfce4-terminal|mate-terminal) exec "$t" -x "${cmd[@]}" ;;
            kitty|foot) exec "$t" "${cmd[@]}" ;;
            wezterm) exec wezterm start -- "${cmd[@]}" ;;
            tilix|lxterminal|qterminal) exec "$t" -e "$(printf '%q ' "${cmd[@]}")" ;;
            *) exec "$t" -e "${cmd[@]}" ;;  # konsole, alacritty, xterm, x-terminal-emulator
        esac
    done
    return 1
}

desktop_dir() {
    local d=""
    command -v xdg-user-dir >/dev/null 2>&1 && d="$(xdg-user-dir DESKTOP 2>/dev/null)"
    { [ -z "$d" ] || [ "$d" = "$HOME" ]; } && d="$HOME/Desktop"
    printf '%s' "$d"
}

pkg_install() {  # sistem paketi kur: $1 Arch, $2 Debian/Ubuntu, $3 Fedora, $4 openSUSE paket adı
    local cmd=()
    if command -v pacman >/dev/null 2>&1; then cmd=(pacman -S --needed --noconfirm "$1")
    elif command -v apt-get >/dev/null 2>&1; then cmd=(apt-get install -y "$2")
    elif command -v dnf >/dev/null 2>&1; then cmd=(dnf install -y "$3")
    elif command -v zypper >/dev/null 2>&1; then cmd=(zypper --non-interactive install "$4")
    else return 1
    fi
    if [ -n "$HEADLESS" ]; then
        command -v pkexec >/dev/null 2>&1 && pkexec "${cmd[@]}"
    else
        sudo "${cmd[@]}"
    fi
}

pyside_ok() {  # $1: ek modül klasörü (boş: yalnızca sistem)
    local pp="${PYTHONPATH:-}"
    [ -n "$1" ] && pp="$1${pp:+:$pp}"
    PYTHONPATH="$pp" "$PY" -c 'import PySide6.QtWidgets, PySide6.QtNetwork' >/dev/null 2>&1
}

check_python() {
    if command -v "$PY" >/dev/null 2>&1 && "$PY" -c 'import sys; sys.exit(sys.version_info < (3, 9))' 2>/dev/null; then
        return 0
    fi
    step "Python 3 is missing — installing it with the system package manager (asks for your password)…"
    if pkg_install python python3 python3 python3 && command -v "$PY" >/dev/null 2>&1; then
        ok "Python 3 installed"
        return 0
    fi
    fail "Python 3.9 or newer is needed. Install it with your package manager and run the installer again."
    return 1
}

fetch_pip_wheel() {  # sistemde pip yoksa: pip'in kendisini PyPI'den indir (çıktı: tekerleğin yolu)
    "$PY" - "$TMP" <<'PYEOF'
import json, os, sys, urllib.request
with urllib.request.urlopen("https://pypi.org/pypi/pip/json", timeout=30) as r:
    info = json.load(r)
url = next(u["url"] for u in info["urls"] if u["filename"].endswith("-py3-none-any.whl"))
path = os.path.join(sys.argv[1], url.rsplit("/", 1)[1])
urllib.request.urlretrieve(url, path)
print(path)
PYEOF
}

ensure_pyside() {
    if [ -z "${ST_FORCE_DOWNLOAD:-}" ] && pyside_ok ""; then
        ok "PySide6 is already on this system"
        return 0
    fi
    if [ -d "$LIB_DIR" ] && pyside_ok "$LIB_DIR"; then
        ok "PySide6 is already downloaded"
        return 0
    fi
    step "PySide6 (the toolkit the app is drawn with) is missing."
    step "Downloading it from the internet — about 100 MB, this can take a few minutes…"
    note "Downloading PySide6 (about 100 MB). This can take a few minutes."
    local pip=()
    if "$PY" -m pip --version >/dev/null 2>&1; then
        pip=("$PY" -m pip)
    else
        step "Getting pip first…"
        local whl
        whl="$(fetch_pip_wheel)" || { fail "Could not download pip. Check your internet connection."; return 1; }
        pip=("$PY" "$whl/pip")
    fi
    mkdir -p "$APP_DIR"
    rm -rf "$LIB_DIR.new"
    echo
    if ! "${pip[@]}" install --target "$LIB_DIR.new" --only-binary=:all: --no-cache-dir \
            --disable-pip-version-check --no-warn-script-location PySide6-Essentials; then
        rm -rf "$LIB_DIR.new"
        echo
        fail "Could not download PySide6. Check your internet connection and run the installer again."
        return 1
    fi
    echo
    rm -rf "$LIB_DIR"
    mv "$LIB_DIR.new" "$LIB_DIR"
    if ! pyside_ok "$LIB_DIR"; then
        fail "PySide6 was downloaded but does not start on this system."
        return 1
    fi
    ok "PySide6 downloaded"
}

check_xcb() {
    # internetten gelen Qt, X11 penceresi için sistemde xcb-cursor kütüphanesini ister (sistem paketi bunu getirir)
    [ -d "$LIB_DIR" ] && [ -n "${DISPLAY:-}" ] || return 0
    local out
    out="$(PYTHONPATH="$LIB_DIR" QT_QPA_PLATFORM=xcb "$PY" -c \
        'from PySide6.QtWidgets import QApplication; QApplication([])' 2>&1)" && return 0
    case "$out" in
        *xcb-cursor*|*xcb_cursor*)
            step "Qt needs one more system library (xcb-cursor)."
            ask "Install it now with the system package manager? It asks for your password. [Y/n] " y
            case "$REPLY" in
                n|N) hint "Without it the app may not open on X11." ;;
                *) if pkg_install xcb-util-cursor libxcb-cursor0 xcb-util-cursor libxcb-cursor0; then
                       ok "xcb-cursor installed"
                   else
                       fail "Could not install xcb-cursor; install it with your package manager."
                   fi ;;
            esac ;;
    esac
}

write_launcher() {
    cat > "$APP_DIR/$APP_ID" <<'EOF'
#!/bin/sh
# S-Timer başlatıcı: PySide6 internetten indirildiyse uygulamanın kendi kopyasını kullanır
DIR="$(dirname "$(readlink -f "$0")")"
[ -d "$DIR/lib" ] && export PYTHONPATH="$DIR/lib${PYTHONPATH:+:$PYTHONPATH}"
exec python3 "$DIR/kapatici.py" "$@"
EOF
    chmod +x "$APP_DIR/$APP_ID"
}

make_icon() {  # uygulamanın kendi çizdiği simgeyi menü ve masaüstü için resme dök
    PYTHONPATH="$LIB_DIR${PYTHONPATH:+:$PYTHONPATH}" QT_QPA_PLATFORM=offscreen "$PY" -B - "$APP_DIR" <<'PYEOF'
import importlib.util, sys
from PySide6.QtGui import QGuiApplication
app = QGuiApplication(sys.argv[:1])
spec = importlib.util.spec_from_file_location("kapatici", sys.argv[1] + "/kapatici.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
sys.exit(0 if mod.make_app_icon().pixmap(256, 256).save(sys.argv[1] + "/icon.png") else 1)
PYEOF
}

write_desktop_files() {
    mkdir -p "$DATA_HOME/applications"
    cat > "$MENU_FILE" <<EOF
[Desktop Entry]
Type=Application
Version=1.0
Name=$APP_NAME
Comment=Shut down the computer after a set time or at a set clock time
Exec="$APP_DIR/$APP_ID"
Icon=$APP_DIR/icon.png
Terminal=false
Categories=Utility;
Keywords=shutdown;power off;timer;
StartupNotify=true
Actions=Uninstall;

[Desktop Action Uninstall]
Name=Uninstall $APP_NAME
Icon=edit-delete
Exec=bash "$APP_DIR/install.sh" --uninstall
EOF
    local desk shortcut
    desk="$(desktop_dir)"
    mkdir -p "$desk"
    shortcut="$desk/$APP_ID.desktop"
    cp "$MENU_FILE" "$shortcut"
    chmod +x "$MENU_FILE" "$shortcut"
    # GNOME masaüstü simgeleri, güvenilir işaretlenmemiş kısayolu açmaz
    command -v gio >/dev/null 2>&1 && gio set "$shortcut" metadata::trusted true >/dev/null 2>&1
    command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database -q "$DATA_HOME/applications" 2>/dev/null
    return 0
}

running() { pgrep -f "$APP_DIR/kapatici.py" >/dev/null 2>&1; }

install() {
    if [ ! -f "$SRC_DIR/kapatici.py" ]; then
        fail "kapatici.py was not found next to install.sh."
        return 1
    fi
    local updating=""
    [ -f "$APP_DIR/kapatici.py" ] && updating=1
    check_python || return 1
    ensure_pyside || return 1
    step "Copying the app…"
    mkdir -p "$APP_DIR"
    if [ "$SRC_DIR" != "$APP_DIR" ]; then
        cp "$SRC_DIR/kapatici.py" "$APP_DIR/kapatici.py"
        cp "$SELF" "$APP_DIR/install.sh"
    fi
    write_launcher
    if ! make_icon; then
        fail "Could not create the app icon."
        return 1
    fi
    step "Adding it to the app menu and the desktop…"
    write_desktop_files
    check_xcb
    echo
    if [ -n "$updating" ]; then
        ok "$APP_NAME is updated."
        running && hint "It is running now: quit it and open it again to use the new version."
        note "$APP_NAME is updated."
        return 0
    fi
    ok "$APP_NAME is installed. Find it in the app menu or on the desktop."
    note "$APP_NAME is installed. Find it in the app menu or on the desktop."
    ask "Start it now? [Y/n] " y
    case "$REPLY" in
        n|N) ;;
        *) if command -v setsid >/dev/null 2>&1; then  # terminal kapanınca uygulama da kapanmasın
               setsid -f "$APP_DIR/$APP_ID" >/dev/null 2>&1 < /dev/null
           else
               nohup "$APP_DIR/$APP_ID" >/dev/null 2>&1 < /dev/null &
           fi ;;
    esac
    return 0
}

uninstall() {  # $1: boş değilse kullanıcı zaten onayladı
    if [ ! -e "$APP_DIR" ] && [ ! -e "$MENU_FILE" ]; then
        ok "$APP_NAME is not installed."
        return 0
    fi
    if [ -z "${1:-}" ]; then
        ask "Remove $APP_NAME from this computer? [y/N] " n
        case "$REPLY" in
            y|Y) ;;
            *) step "Nothing was removed."; return 0 ;;
        esac
    fi
    running && hint "It is still running; quit it from its window."
    rm -f "$MENU_FILE" "$(desktop_dir)/$APP_ID.desktop"
    rm -rf "$APP_DIR"  # PySide6 indirildiyse o da burada
    rm -f "$CONFIG_HOME/$APP_NAME/$APP_NAME.conf"  # uygulamanın ayarları
    rmdir "$CONFIG_HOME/$APP_NAME" 2>/dev/null
    command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database -q "$DATA_HOME/applications" 2>/dev/null
    ok "$APP_NAME was removed."
    note "$APP_NAME was removed."
    return 0
}

choose() {
    if [ -f "$APP_DIR/kapatici.py" ]; then
        if [ "$SRC_DIR" = "$APP_DIR" ]; then  # kurulu kopyadan açıldı: yalnızca kaldırma anlamlı
            uninstall
            return
        fi
        ask "$APP_NAME is already installed. [U]pdate, [R]emove or [Q]uit? " u
        case "$REPLY" in
            r|R) uninstall confirmed ;;
            q|Q) step "Nothing was changed." ;;
            *) install ;;
        esac
    else
        ask "Install $APP_NAME? [Y/n] " y
        case "$REPLY" in
            n|N) step "Nothing was changed." ;;
            *) install ;;
        esac
    fi
}

main() {
    if [ "$(id -u)" = "0" ]; then
        echo "Run the installer as your normal user, without sudo." >&2
        exit 1
    fi
    if ! { [ -t 0 ] && [ -t 1 ]; }; then
        relaunch_in_terminal "$@" || HEADLESS=1
    fi
    TMP="$(mktemp -d)"
    trap 'rm -rf "$TMP"' EXIT
    header
    local rc=0
    case "${1:-}" in
        --uninstall|-u) uninstall "$HEADLESS" || rc=$? ;;  # terminal yoksa menüdeki seçim onay sayılır
        --install|-i) install || rc=$? ;;
        "") choose || rc=$? ;;
        *) echo "Usage: bash install.sh [--install | --uninstall]" >&2; rc=2 ;;
    esac
    if [ -n "${ST_IN_TERMINAL:-}" ]; then  # kendi açtığımız terminal hemen kapanmasın
        printf '\n   %sPress Enter to close…%s' "$DIM" "$RESET"
        read -r _ || true
    fi
    exit "$rc"
}

main "$@"
