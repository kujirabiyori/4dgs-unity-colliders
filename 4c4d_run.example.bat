@echo off
rem Template. Copy this file to "4c4d_run.bat" and edit the lines marked EDIT.
rem Usage: 4c4d_run.bat <command...>   (runs the command in the 4C4D conda env, inside the 4C4D folder)

rem EDIT: folder of https://github.com/yangzf-1023/4C4D
set "FOURC4D_ROOT=C:\path\to\4C4D"
rem EDIT: activate.bat of your conda
set "CONDA_ACTIVATE=C:\path\to\anaconda3\Scripts\activate.bat"
rem EDIT: name of the conda env for 4C4D
set "CONDA_ENV=4c4d"

set "PYTHONUTF8=1"
set "PYTHONUNBUFFERED=1"
call "%CONDA_ACTIVATE%" "%CONDA_ENV%" || exit /b 1
cd /d "%FOURC4D_ROOT%" || exit /b 1
%*
