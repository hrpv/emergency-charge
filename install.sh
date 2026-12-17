#!/bin/sh
# Installation auf dem Cerbo GX (per SSH als root):
#   sh install.sh            installieren
#   sh install.sh uninstall  entfernen
set -e
DIR=/data/emergency_charge
LINK=/service/emergency-charge
MARK='# emergency_charge'

if [ "$1" = "uninstall" ]; then
    svc -d "$LINK" 2>/dev/null || true
    sleep 2
    rm -f "$LINK"
    [ -f /data/rc.local ] && sed -i "\|$MARK|d" /data/rc.local
    echo "Entfernt (Dateien in $DIR bleiben liegen)."
    exit 0
fi

SRC=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$DIR/service/log"
[ "$SRC" = "$DIR" ] || cp "$SRC/emergency_charge.py" "$DIR/emergency_charge.py"
chmod +x "$DIR/emergency_charge.py"

cat > "$DIR/service/run" <<'RUN'
#!/bin/sh
exec 2>&1
exec python3 /data/emergency_charge/emergency_charge.py
RUN
cat > "$DIR/service/log/run" <<'RUN'
#!/bin/sh
exec multilog t s25000 n4 /var/log/emergency_charge
RUN
chmod +x "$DIR/service/run" "$DIR/service/log/run"

# Nach Neustart/Firmware-Update wieder einhängen
[ -f /data/rc.local ] || { echo '#!/bin/sh' > /data/rc.local; }
chmod +x /data/rc.local
grep -q "$MARK" /data/rc.local || \
    echo "ln -sfn $DIR/service $LINK $MARK" >> /data/rc.local

ln -sfn "$DIR/service" "$LINK"
echo "Installiert. Log:  tail -f /var/log/emergency_charge/current | tai64nlocal"
echo "Test der Messwerte: python3 $DIR/emergency_charge.py --status"
