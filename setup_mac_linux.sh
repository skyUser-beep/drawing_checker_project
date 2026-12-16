
#!/usr/bin/env bash
set -e

python3 -m venv venv
source venv/bin/activate

python -m pip install --upgrade pip
pip install -r requirements.txt

python -m drawing_checker make-sample

echo "Done. Run:"
echo "python -m drawing_checker gui"
echo "python -m drawing_checker web"

