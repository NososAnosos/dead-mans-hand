#!/bin/bash
cd /home/nosos/Projects/dead-mans-hand || exit 1
mkdir -p tests/differential/results
.venv/bin/python tests/differential/run_differential.py --hands 100000 --seed 777001 --start 0 --evaluator 200000 --out tests/differential/results/summary.json > tests/differential/results/campaign.log 2>&1
echo "EXIT:$?" >> tests/differential/results/campaign.log
