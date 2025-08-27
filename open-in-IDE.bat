

echo off

call "C:\Program Files\ArcGIS\Pro\bin\Python\Scripts\activate.bat" hyperspectral

rem cd to the path of this batch file
cd /D "%~dp0"

start code .

exit
