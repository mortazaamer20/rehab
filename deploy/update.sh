#!/bin/bash
# Run this to update the app after pushing new code
# Usage: sudo bash /var/www/rehab/deploy/update.sh

set -e
cd /var/www/rehab

echo "=== Pulling latest code ==="
git pull

echo "=== Installing dependencies ==="
venv/bin/pip install -r requirements.txt -q

echo "=== Migrating ==="
venv/bin/python manage.py migrate --noinput

echo "=== Collecting static files ==="
venv/bin/python manage.py collectstatic --noinput

echo "=== Restarting service ==="
chown -R www-data:www-data /var/www/rehab
systemctl restart rehab

echo "Done."
