#!/bin/bash
# Pokemon Card Scanner - Development Runner

cd "$(dirname "$0")"

# Activate venv
source .venv/bin/activate

# Check if catalog exists
if [ ! -d "data/tcgcsv" ] || [ ! -f "data/tcgcsv/sets.csv" ]; then
    echo "Catalog not found. Run: python -m app.catalog refresh"
    echo "This will download the TCGCSV Pokemon catalog (~5-10 minutes)"
    exit 1
fi

# Check for .env
if [ ! -f ".env" ]; then
    echo "Warning: .env file not found. Copy .env.example to .env and add your API key."
fi

# Start the server
echo "Starting Pokemon Card Scanner on http://localhost:9000"
python -m uvicorn app.main:app --host 0.0.0.0 --port 9000 --reload
