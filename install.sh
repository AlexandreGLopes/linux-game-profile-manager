#!/bin/bash
set -e

APP_NAME="Game Profile Manager"
APP_ID="game-profile-manager"
INSTALL_DIR="$HOME/.local/share/$APP_ID"
BIN_DIR="$HOME/.local/bin"
DESKTOP_DIR="$HOME/.local/share/applications"

echo "Instalando dependências..."
sudo apt update
sudo apt install -y python3 python3-gi python3-gi-cairo gir1.2-gtk-3.0 pkexec

echo "Criando pastas..."
mkdir -p "$INSTALL_DIR"
mkdir -p "$BIN_DIR"
mkdir -p "$DESKTOP_DIR"

echo "Copiando app.py e pacote gpm/..."
cp app.py "$INSTALL_DIR/app.py"
chmod +x "$INSTALL_DIR/app.py"
rm -rf "$INSTALL_DIR/gpm"
cp -r gpm "$INSTALL_DIR/gpm"
find "$INSTALL_DIR/gpm" -name __pycache__ -type d -prune -exec rm -rf {} +

echo "Instalando helper root (AMD/NVIDIA/ntsync) em /usr/local/libexec..."
sudo install -d -m 0755 /usr/local/libexec
sudo install -m 0755 -o root -g root helpers/gpm-helper /usr/local/libexec/gpm-helper
sudo rm -f /usr/local/libexec/gpm-amd-helper   # nome antigo (até a v2.0)

echo "Criando lançador..."
cat > "$BIN_DIR/$APP_ID" <<EOF
#!/bin/bash
exec python3 "$INSTALL_DIR/app.py"
EOF

chmod +x "$BIN_DIR/$APP_ID"

echo "Criando arquivo .desktop..."
cat > "$DESKTOP_DIR/$APP_ID.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=$APP_NAME
Comment=Gerenciador de perfis de launch options para jogos Linux/Steam
Exec=$BIN_DIR/$APP_ID
Icon=applications-games
Terminal=false
Categories=Game;Utility;
StartupNotify=true
EOF

chmod +x "$DESKTOP_DIR/$APP_ID.desktop"

echo "Atualizando menu..."
update-desktop-database "$DESKTOP_DIR" 2>/dev/null || true

echo "Instalação concluída."
echo "Abra pelo menu procurando por: $APP_NAME"
