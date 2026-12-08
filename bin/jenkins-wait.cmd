@echo off
uv run --no-project --quiet --python 3.13 "%~dp0..\tools\jenkins_wait.py" %*
