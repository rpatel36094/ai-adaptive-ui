# AI Adaptive UI (HCI) Demo

This project demonstrates AI-based adaptive human-computer interaction in a small task dashboard.

## Adaptive behaviors
- Theme adaptation (dark mode) based on interaction timestamps
- Layout adaptation (category reordering) based on click/task signals
- Accessibility adaptation (button scaling) based on misclick signals
- Productivity assistance (suggested category) based on completion rates
- Optional ML refinement (KMeans) if scikit-learn is installed

## Run
python -m venv .venv
# Windows: .venv\Scripts\activate
# Mac/Linux: source .venv/bin/activate
pip install -r requirements.txt
python app.py
Open http://127.0.0.1:5000
