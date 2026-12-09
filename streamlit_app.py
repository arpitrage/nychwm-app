"""Streamlit Community Cloud entrypoint: serve the app from the bundled model data only.

Sets NYCHWM_ROOT to ./bundle (unless already set) before the app imports nychwm, then runs app/app.py.
"""
import os
import runpy
from pathlib import Path

HERE = Path(__file__).resolve().parent
os.environ.setdefault("NYCHWM_ROOT", str(HERE / "bundle"))
runpy.run_path(str(HERE / "app" / "app.py"), run_name="__main__")
