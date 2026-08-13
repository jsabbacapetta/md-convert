#!/bin/zsh
# Installa la Quick Action "Converti in Markdown" nel menu contestuale del Finder.
# Rieseguibile: sovrascrive la versione precedente.

set -euo pipefail

PROJECT_DIR="${PROJECT_DIR:-$HOME/Documents/Projects/md-convert}"
# L'ambiente sta fuori da iCloud (vedi scripts/setup.sh); il venv nel progetto e'
# solo un ripiego per installazioni fatte a mano.
for candidate in "${UV_PROJECT_ENVIRONMENT:-$HOME/.venvs/md-convert}/bin/md-convert" \
                 "$PROJECT_DIR/.venv/bin/md-convert"; do
  [[ -x "$candidate" ]] && BIN="$candidate" && break
done
BIN="${BIN:-}"
SERVICE_NAME="${SERVICE_NAME:-Converti in Markdown}"
SERVICES_DIR="$HOME/Library/Services"
WORKFLOW="$SERVICES_DIR/$SERVICE_NAME.workflow"
LOG="$HOME/Library/Logs/md-convert.log"

if [[ -z "$BIN" ]]; then
  print -u2 "md-convert non trovato — esegui prima: $PROJECT_DIR/scripts/setup.sh"
  exit 1
fi

mkdir -p "$WORKFLOW/Contents"

cat > "$WORKFLOW/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
	<key>NSServices</key>
	<array>
		<dict>
			<key>NSMenuItem</key>
			<dict>
				<key>default</key>
				<string>$SERVICE_NAME</string>
			</dict>
			<key>NSMessage</key>
			<string>runWorkflowAsService</string>
			<key>NSSendFileTypes</key>
			<array>
				<string>public.item</string>
			</array>
		</dict>
	</array>
</dict>
</plist>
PLIST

# Lo script riceve i percorsi selezionati come argomenti ("$@").
read -r -d '' SCRIPT <<SHELL || true
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
mkdir -p "\$HOME/Library/Logs"
{
  echo "--- \$(date '+%Y-%m-%d %H:%M:%S') \$# elementi"
  "$BIN" convert "\$@"
} >> "$LOG" 2>&1
rc=\$?   # 'status' e' read-only in zsh
if [ \$rc -eq 0 ]; then
  osascript -e 'display notification "Conversione completata" with title "md-convert"'
else
  osascript -e 'display notification "Errore: vedi ~/Library/Logs/md-convert.log" with title "md-convert"'
fi
SHELL

# Escape XML per il plist
ESCAPED=$(printf '%s' "$SCRIPT" | sed -e 's/&/\&amp;/g' -e 's/</\&lt;/g' -e 's/>/\&gt;/g')

cat > "$WORKFLOW/Contents/document.wflow" <<WFLOW
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
	<key>AMApplicationBuild</key><string>528</string>
	<key>AMApplicationVersion</key><string>2.10</string>
	<key>AMDocumentVersion</key><string>2</string>
	<key>actions</key>
	<array>
		<dict>
			<key>action</key>
			<dict>
				<key>AMAccepts</key>
				<dict>
					<key>Container</key><string>List</string>
					<key>Optional</key><true/>
					<key>Types</key><array><string>com.apple.cocoa.string</string></array>
				</dict>
				<key>AMActionVersion</key><string>2.0.3</string>
				<key>AMProvides</key>
				<dict>
					<key>Container</key><string>List</string>
					<key>Types</key><array><string>com.apple.cocoa.string</string></array>
				</dict>
				<key>ActionBundlePath</key><string>/System/Library/Automator/Run Shell Script.action</string>
				<key>ActionName</key><string>Run Shell Script</string>
				<key>ActionParameters</key>
				<dict>
					<key>COMMAND_STRING</key>
					<string>$ESCAPED</string>
					<key>CheckedForUserDefaultShell</key><true/>
					<key>inputMethod</key><integer>1</integer>
					<key>shell</key><string>/bin/zsh</string>
					<key>source</key><string></string>
				</dict>
				<key>BundleIdentifier</key><string>com.apple.RunShellScript</string>
				<key>CFBundleVersion</key><string>2.0.3</string>
				<key>CanShowSelectedItemsWhenRun</key><false/>
				<key>CanShowWhenRun</key><true/>
				<key>Category</key><array><string>AMCategoryUtilities</string></array>
				<key>Class Name</key><string>RunShellScriptAction</string>
				<key>InputUUID</key><string>4B1D1D5F-0000-4000-A000-000000000001</string>
				<key>Keywords</key><array><string>Shell</string><string>Script</string></array>
				<key>OutputUUID</key><string>4B1D1D5F-0000-4000-A000-000000000002</string>
				<key>UUID</key><string>4B1D1D5F-0000-4000-A000-000000000003</string>
				<key>UnlocalizedApplications</key><array><string>Automator</string></array>
				<key>arguments</key><dict/>
				<key>isViewVisible</key><integer>1</integer>
				<key>location</key><string>309.000000:253.000000</string>
				<key>nibPath</key><string>/System/Library/Automator/Run Shell Script.action/Contents/Resources/Base.lproj/main.nib</string>
			</dict>
			<key>isViewVisible</key><integer>1</integer>
		</dict>
	</array>
	<key>connectors</key><dict/>
	<key>workflowMetaData</key>
	<dict>
		<key>applicationBundleIDsByPath</key><dict/>
		<key>applicationPaths</key><array/>
		<key>inputTypeIdentifier</key><string>com.apple.Automator.fileSystemObject</string>
		<key>outputTypeIdentifier</key><string>com.apple.Automator.nothing</string>
		<key>presentationMode</key><integer>11</integer>
		<key>processesInput</key><integer>0</integer>
		<key>serviceInputTypeIdentifier</key><string>com.apple.Automator.fileSystemObject</string>
		<key>serviceOutputTypeIdentifier</key><string>com.apple.Automator.nothing</string>
		<key>serviceProcessesInput</key><integer>0</integer>
		<key>systemImageName</key><string>NSActionTemplate</string>
		<key>useAutomaticInputType</key><integer>0</integer>
		<key>workflowTypeIdentifier</key><string>com.apple.Automator.servicesMenu</string>
	</dict>
</dict>
</plist>
WFLOW

plutil -lint "$WORKFLOW/Contents/Info.plist" >/dev/null
plutil -lint "$WORKFLOW/Contents/document.wflow" >/dev/null

# Forza il rilevamento del nuovo servizio
/System/Library/CoreServices/pbs -flush 2>/dev/null || true

print "Quick Action installata: $WORKFLOW"
print "Nel Finder: tasto destro su uno o piu' file → Servizi (o Azione rapida) → $SERVICE_NAME"
print "Log delle conversioni: $LOG"
