
echo off

call "C:\Users\exactly\Anaconda3\Scripts\activate.bat" hyperspectral

rem cd to the path of this batch file
cd /D "%~dp0"

python normalize_all.py arguments.json

pause