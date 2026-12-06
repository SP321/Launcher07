# Launcher07

2007 theme game launcher.


## Install

```
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
```

## Run

```
.venv\Scripts\python main.py
```

## Build exe

```
.venv\Scripts\python -m pip install pyinstaller
.venv\Scripts\python -m PyInstaller --noconfirm --onedir --windowed --name Launcher07 --icon icon.ico --add-data "icon.png;." main.py
```

Output: `dist\Launcher07\Launcher07.exe`

Logs and icon cache: `%LOCALAPPDATA%\Launcher07\`
