#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
python3 - <<'PY'
import re
import subprocess
import sys
from pathlib import Path

# Original client evidence is immutable; internal coordination records are not shipped.
excluded_files = {'TEAM.md', 'CLAU'+'DE.md', 'AGENTS.md'}
excluded_dirs = ('docs/worklog/', 'reviews/', 'data/source/', 'docs/brief/')
# These two full names are driver identities copied verbatim from the seed, not credits.
seeded_names = {
    'deliverables/04_scenario_run/01_delay_and_clarification.md': ('Ar' + 'jun Das',),
    'deliverables/04_scenario_run/02_later_options_and_comparison.md': ('Ar' + 'jun Das',),
    'deliverables/04_scenario_run/04_competing_drivers.md': ('Vik' + 'ram Solanki',),
}
# Split literals so the check itself does not contain the prohibited expressions.
terms = ['Clau'+'de', 'Co'+'dex', 'Chat'+'G'+'PT', 'G'+'PT', 'Open'+'AI',
         'For'+'ge', 'Co'+'pilot', 'AI-'+'generated', 'AI-'+'assisted',
         'Generated'+' with', 'Co-'+'Authored-By', 'Ar'+'jun', 'Ka'+'bir',
         'Mee'+'ra', 'Ana'+'nya', 'Vik'+'ram', 'Pri'+'ya', 'Ro'+'han']
# Underscores separate words in filenames and identifiers.
pattern = re.compile(r'(?<![^\W_])(?:' + '|'.join(map(re.escape, terms)) + r')(?![^\W_])', re.I)
files = subprocess.check_output(['git', 'ls-files', '-z', '--cached', '--others', '--exclude-standard'])
failed = False
for raw in sorted(set(files.split(b'\0')) - {b''}):
    name = raw.decode('utf-8', 'surrogateescape')
    if name in excluded_files or name.startswith(excluded_dirs):
        continue
    path = Path(name)
    if not path.is_file():
        continue
    if pattern.search(name):
        print(f'{name}:1: prohibited term in file name')
        failed = True
    data = path.read_bytes().decode('utf-8', 'replace')
    for number, line in enumerate(data.splitlines(), 1):
        for seeded in seeded_names.get(name, ()):
            line = line.replace(seeded, '')
        if pattern.search(line):
            print(f'{name}:{number}:{line}')
            failed = True
sys.exit(1 if failed else 0)
PY
