@echo off
rem Run once a day after 18:00 JST. The sources keep only the latest day (JSF) or the last few days (TSE margin).
cd /d %~dp0
python -m equitylab.collect daily >> data\collect.log 2>&1
