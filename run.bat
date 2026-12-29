@echo off
cd /d %~dp0
python -m equitylab.server %*
