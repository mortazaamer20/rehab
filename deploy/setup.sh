#!/bin/bash
# Run this script once on the Ubuntu server as root (or with sudo)
# Usage: sudo bash setup.sh

set -e

APP_DIR=/var/www/rehab
REPO_URL=https://github.com/mortazaamer20/rehab.git
PYTHON=python3

echo "=== 1. System packages ==="
apt-get update -q
apt-get install -y python3 python3-pip python3-venv git nginx

echo "=== 2. App directory ==="
mkdir -p $APP_DIR
cd $APP_DIR

echo "=== 3. Clone / pull repo ==="
if [ -d ".git" ]; then
    git pull
else
    git clone $REPO_URL .
fi

echo "=== 4. Python virtualenv ==="
$PYTHON -m venv venv
venv/bin/pip install --upgrade pip -q
venv/bin/pip install -r requirements.txt -q

echo "=== 5. .env file ==="
if [ ! -f ".env" ]; then
    cp deploy/.env.example .env
    SECRET=$(venv/bin/python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())")
    sed -i "s|your-secret-key-here-change-in-production|$SECRET|" .env
    SERVER_IP=$(hostname -I | awk '{print $1}')
    sed -i "s|192.168.1.100,rehab.local|$SERVER_IP|" .env
    echo ""
    echo ">>> .env created. Edit /var/www/rehab/.env to set DJANGO_ALLOWED_HOSTS if needed."
    echo ""
fi

echo "=== 6. Migrate & collectstatic ==="
mkdir -p logs backups media
venv/bin/python manage.py migrate --noinput
venv/bin/python manage.py collectstatic --noinput

echo "=== 7. Permissions ==="
chown -R www-data:www-data $APP_DIR

echo "=== 8. systemd service ==="
cp deploy/rehab.service /etc/systemd/system/rehab.service
systemctl daemon-reload
systemctl enable rehab
systemctl restart rehab

echo "=== 9. nginx ==="
cp deploy/nginx.conf /etc/nginx/sites-available/rehab
ln -sf /etc/nginx/sites-available/rehab /etc/nginx/sites-enabled/rehab
rm -f /etc/nginx/sites-enabled/default
nginx -t
systemctl restart nginx

SERVER_IP=$(hostname -I | awk '{print $1}')
echo ""
echo "========================================="
echo "  Done! Open http://$SERVER_IP in your browser."
echo "========================================="
