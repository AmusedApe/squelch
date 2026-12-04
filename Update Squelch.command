#!/bin/bash
# Double-click this file to refresh the listings from the real show feeds.
cd "$(dirname "$0")" || exit 1
echo "Reading every show's feed. This takes about a minute..."
echo
python3 tools/update.py 2>&1 | tee update-log.txt
python3 tools/make_single.py 2>&1 | tee -a update-log.txt
echo
echo "Done. A copy of everything above is saved in update-log.txt"
open site/index.html
read -r -p "Press Return to close this window."
