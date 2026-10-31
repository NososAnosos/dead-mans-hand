#!/bin/bash
cd /home/nosos/Projects/dead-mans-hand || exit 1
set -a
. /home/nosos/.config/fleet/cursor.env
set +a
timeout 1800 /home/nosos/.local/bin/cursor-agent --trust -p "$(cat cursor-phase1-fix-brief.txt)" > cursor-phase1-fix-run.log 2>&1
echo "EXIT:$?" >> cursor-phase1-fix-run.log
