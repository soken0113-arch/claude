#!/bin/bash
# めっき業務システム セットアップスクリプト
# Usage: bash setup.sh [install_dir]
set -e

INSTALL_DIR="${1:-$HOME/mekki_app}"

echo "Setting up mekki app in: $INSTALL_DIR"

# Create directory structure
mkdir -p "$INSTALL_DIR/templates" "$INSTALL_DIR/static"

# Copy application files
cp app.py "$INSTALL_DIR/"
cp requirements.txt "$INSTALL_DIR/"
cp templates/*.html "$INSTALL_DIR/templates/"
cp static/style.css "$INSTALL_DIR/static/"

# Create virtual environment and install dependencies
python3 -m venv "$INSTALL_DIR/venv"
"$INSTALL_DIR/venv/bin/pip" install -r requirements.txt

# Create startup script
cat > "$INSTALL_DIR/run.sh" << 'EOF'
#!/bin/bash
# めっき業務システム 起動スクリプト
set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

venv/bin/python app.py
EOF
chmod +x "$INSTALL_DIR/run.sh"

echo ""
echo "Setup complete!"
echo "To start the app: cd $INSTALL_DIR && ./run.sh"
echo "Then open: http://localhost:5000"
