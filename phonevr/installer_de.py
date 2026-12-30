"""The installer's sentences in German: English as it stands in installer.py, then the German."""

SAY = {
    'Press Enter to go on. ': 'Weiter mit Enter. ',
    'Yes': 'Ja', 'No': 'Nein', 'Install': 'Installieren', 'Update': 'Aktualisieren', 'Not now': 'Jetzt nicht', 'Open it': 'Öffnen',
    'Try again': 'Nochmal versuchen', 'Stop': 'Aufhören', 'Replace it': 'Ersetzen', 'Copy it': 'Kopieren', 'Skip': 'Überspringen',
    'Remove it': 'Entfernen', 'Keep it': 'Behalten',
    'adb is missing. Please run the install command again: it brings it.':
        'adb fehlt. Führe den Installationsbefehl noch einmal aus, er bringt es mit.',
    'Getting the Python packages (about 100 MB, a minute or two)...': 'Lade die Python-Pakete (etwa 100 MB, ein bis zwei Minuten)...',
    'The Python packages could not be fetched. Check the internet connection and run the setup again.':
        'Die Python-Pakete konnten nicht geladen werden. Prüfe die Internetverbindung und starte das Setup noch einmal.',
    'Open the Frametop page now?': 'Die Frametop-Seite jetzt öffnen?',
    'Frametop is not installed yet.': 'Frametop ist noch nicht installiert.',
    'Looking for your phone...': 'Suche dein Handy...',
    'Looking for the pairing code on the network...': 'Suche das Kopplungsfenster im Netzwerk...',
    'Type the six numbers the phone shows:': 'Tippe die sechs Ziffern ein, die das Handy zeigt:',
    'Paired. Connecting...': 'Gekoppelt. Verbinde...',
    'The phone is not connected yet.': 'Das Handy ist noch nicht verbunden.',
    'The app is not on the phone yet.': 'Die App ist noch nicht auf dem Handy.',
    'The app was left as it was.': 'Die App wurde nicht verändert.',
    'Putting the app on the phone (look at the phone: it may ask you to allow it)...':
        'Installiere die App auf dem Handy (falls das Handy fragt: zustimmen)...',
    'Copying the home screen. Please leave the phone alone...': 'Kopiere den Homescreen. Bitte das Handy nicht berühren...',
    'Removed.': 'Entfernt.',
    'The phone stopped answering. Unlock it, and run the setup again.':
        'Das Handy antwortet nicht mehr. Entsperre es und starte das Setup noch einmal.',
    'This phone has an older Android. Real Phone VR needs Android 13 or newer.':
        'Dieses Handy hat ein älteres Android. Real Phone VR braucht Android 13 oder neuer.',
    'More than one phone is connected. Turn off "Wireless debugging" on the others, and run the setup again.':
        'Es sind mehrere Handys verbunden. Schalte bei den anderen „Debugging über WLAN“ aus und starte das Setup noch einmal.',
}

# the longer ones, by their first words
LONG = {
    'Real Phone VR sees your phone': 'Real Phone VR sieht dein Handy durch die Kameras des Headsets und braucht dafür Frametop.\n\n'
        'Installiere zuerst Frametop, mit Häkchen bei „Hand tracking“:\nhttps://github.com/Frametop/frametop#install-on-the-headset\n\n'
        'Starte dann dieses Setup noch einmal.',
    'Frametop is there, but': 'Frametop ist da, darf die Kameras aber noch nicht lesen. Starte sein Installationsprogramm noch einmal, '
        'mit Häkchen bei „Hand tracking“, und danach dieses Setup.',
    'Get your phone ready.': 'Mach dein Handy bereit. Es muss im selben WLAN sein wie das Headset.\n\n'
        '1. Öffne die Einstellungen, dann „Telefoninfo“ (bei Samsung dort „Softwareinformationen“). Tippe siebenmal auf „Buildnummer“.\n'
        '2. Geh zurück und suche „Entwickleroptionen“ (oft unter „System“).\n'
        '3. Schalte „Debugging über WLAN“ ein und tippe auf den Namen, um es zu öffnen.\n'
        '4. Tippe auf „Gerät mit Kopplungscode koppeln“. Lass das offen.\n\n'
        'Bei einem Samsung muss dafür die „Automatische Sperre“ aus sein (Einstellungen, Sicherheit und Datenschutz). Sie schützt das Handy, '
        'schalte sie also nach VR wieder ein.\n\nDrücke dann hier OK.',
    'Type the "IP address & port"': 'Tippe „IP-Adresse und Port“ ein, wie das Handy sie beim Kopplungscode zeigt, '
        'mit Punkten und Doppelpunkt (etwa 192.168.1.20:37123):',
    'The phone is paired, but': 'Das Handy ist gekoppelt, aber noch nicht verbunden. Schalte „Debugging über WLAN“ am Handy aus und wieder ein '
        'und drücke dann OK.',
    'That did not work.': 'Das hat nicht geklappt. Der Code ist jedes Mal ein anderer: Schließ ihn am Handy und öffne ihn neu.\n\nNochmal versuchen?',
    'Install the Real Phone VR app': 'Die Real-Phone-VR-App jetzt auf dem Handy installieren?',
    'Update the Real Phone VR app': 'Die Real-Phone-VR-App auf dem Handy jetzt aktualisieren?\n\nFalls das Handy gerade trackt, endet das damit.',
    'The phone has a Real Phone VR app': 'Auf dem Handy ist eine Real-Phone-VR-App aus einer anderen Quelle, die sich nicht aktualisieren lässt.\n\n'
        'Diese entfernen und die neue installieren?',
    'Copy your phone\'s home screen': 'Den Homescreen deines Handys kopieren, damit er in VR genauso aussieht?\n\n'
        'Das Handy bedient sich dabei ein bis zwei Minuten selbst. Entsperre es vorher und berühre es nicht, bis es fertig ist. '
        'Die Kopie bleibt auf diesem Headset.',
    'The home screen could not be copied.': 'Der Homescreen konnte nicht kopiert werden. Alles andere geht trotzdem: '
        'In VR siehst du alle Apps, wenn du nach oben wischst.',
    'Take Real Phone VR off': 'Real Phone VR von diesem Headset entfernen?\n\nDie App auf dem Handy bleibt: Entferne sie dort wie jede andere.',
    'All done!': 'Fertig!\n\nDie App ist auf deinem Handy offen. Setz das Headset auf und drücke am Handy auf „Tracking starten“. '
        'Der Bildschirm erscheint in VR genau auf dem Handy.\n\nZum Beenden drei Finger zwei Sekunden auf das Handy halten.',
}


def german(text):
    return SAY.get(text) or next((de for en, de in LONG.items() if text.startswith(en)), text)
