#!/bin/zsh
# Installa l'agent launchd che converte tutto cio' che cade nella cartella di drop.
# Rieseguibile: ricarica la versione precedente.
#
# WatchPaths fa scattare l'agent quando la cartella cambia; StartInterval e' la rete
# di sicurezza, perche' WatchPaths ogni tanto perde un evento (file arrivati mentre
# la macchina dormiva, scritture atomiche, sync).

set -euo pipefail

PROJECT_DIR="${PROJECT_DIR:-$HOME/Documents/Projects/md-convert}"
LABEL="${LABEL:-com.jack.md-convert-watch}"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
LOG="$HOME/Library/Logs/md-convert-watch.log"
INTERVAL="${INTERVAL:-900}"

for candidate in "${UV_PROJECT_ENVIRONMENT:-$HOME/.venvs/md-convert}/bin/md-convert" \
                 "$PROJECT_DIR/.venv/bin/md-convert"; do
  [[ -x "$candidate" ]] && BIN="$candidate" && break
done
if [[ -z "${BIN:-}" ]]; then
  print -u2 "md-convert non trovato — esegui prima: $PROJECT_DIR/scripts/setup.sh"
  exit 1
fi

# La cartella sorvegliata viene letta dalla configurazione, cosi' non ci sono due verita'.
WATCH_DIR=$("$BIN" watch-folder)
mkdir -p "$WATCH_DIR" "$(dirname "$LOG")" "$HOME/Library/LaunchAgents"

cat > "$PLIST" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
	<key>Label</key>
	<string>$LABEL</string>
	<key>ProgramArguments</key>
	<array>
		<string>$BIN</string>
		<string>watch</string>
	</array>
	<key>WatchPaths</key>
	<array>
		<string>$WATCH_DIR</string>
	</array>
	<key>StartInterval</key>
	<integer>$INTERVAL</integer>
	<key>RunAtLoad</key>
	<true/>
	<key>ThrottleInterval</key>
	<integer>15</integer>
	<key>ProcessType</key>
	<string>Background</string>
	<key>LowPriorityIO</key>
	<true/>
	<key>EnvironmentVariables</key>
	<dict>
		<key>PATH</key>
		<string>/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin</string>
	</dict>
	<key>StandardOutPath</key>
	<string>$LOG</string>
	<key>StandardErrorPath</key>
	<string>$LOG</string>
</dict>
</plist>
PLIST

plutil -lint "$PLIST" >/dev/null

launchctl bootout "gui/$UID/$LABEL" 2>/dev/null || true
launchctl bootstrap "gui/$UID" "$PLIST"
launchctl enable "gui/$UID/$LABEL"

print "Agent installato: $LABEL"
print "  cartella : $WATCH_DIR"
print "  originali: $WATCH_DIR/_convertiti/AAAA-MM/   falliti: $WATCH_DIR/_falliti/"
print "  intervallo di sicurezza: ${INTERVAL}s"
print "  log      : $LOG"
print ""
print "Per fermarlo:  launchctl bootout gui/$UID/$LABEL"
print "Per riavviarlo: launchctl kickstart -k gui/$UID/$LABEL"
